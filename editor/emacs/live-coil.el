;;; live-coil.el --- Edit running Coil programs -*- lexical-binding: t; -*-

;; Package-Requires: ((emacs "28.1") (cider "1.7"))
;; Requires Coil's editor package on load-path.

(require 'coil-eval)
(require 'compile)
(require 'easymenu)
(require 'nrepl-client)

(defgroup live-coil nil "Live programming for Coil." :group 'languages)

(defcustom live-coil-build-arguments nil
  "Extra arguments to `coil build' when jacking in.
Set this in directory-local variables for a custom profile.  When nil,
a [profile.live] in Coil.toml is selected automatically."
  :type '(repeat string))
(put 'live-coil-build-arguments 'safe-local-variable
     (lambda (value) (and (listp value) (cl-every #'stringp value))))

(defcustom live-coil-startup-timeout 30
  "Seconds to wait for the built program to open its nREPL port."
  :type 'number)

(cl-defstruct live-coil--project root port build program repl log pending)
(defvar live-coil--projects (make-hash-table :test #'equal))
(defvar-local live-coil--repl-project nil)
(defvar-local live-coil--source nil)
(defvar-local live-coil--module nil)
(defvar-local live-coil--prompt nil)
(defvar-local live-coil--input nil)
(defvar-local live-coil--history nil)
(defvar-local live-coil--history-index -1)
(defvar-local live-coil--history-draft nil)
(defvar-local live-coil--result-marker nil)

(defun live-coil--project ()
  (or live-coil--repl-project
      (progn
        (when (file-remote-p default-directory)
          (user-error "Live Coil expects a local project"))
        (let ((root (file-name-as-directory (file-truename (coil-project-root)))))
          (or (gethash root live-coil--projects)
              (puthash root (make-live-coil--project :root root)
                       live-coil--projects))))))

(defun live-coil--buffer-name (project kind)
  (format "*Live Coil %s · %s*" kind
          (abbreviate-file-name (directory-file-name (live-coil--project-root project)))))

(defun live-coil--port-file (project)
  (expand-file-name ".nrepl-port" (live-coil--project-root project)))

(defun live-coil--read-port (project)
  (when-let ((text (ignore-errors
                     (with-temp-buffer
                       (insert-file-contents (live-coil--port-file project) nil 0 32)
                       (string-trim (buffer-string))))))
    (when (string-match-p "\\`[0-9]+\\'" text)
      (let ((port (string-to-number text)))
        (and (<= 1 port 65535) port)))))

(defun live-coil--filter (process chunk)
  ;; Use CIDER's bencode codec without its Clojure REPL/session lifecycle.
  (let ((input (process-get process 'input))
        (responses (process-get process 'responses)))
    (queue-enqueue input chunk)
    (condition-case err
        (nrepl-bdecode input responses)
      (error (process-put process 'failure (error-message-string err))
             (delete-process process)))
    (while (and (process-get process 'handler) (queue-head responses))
      (let* ((response (queue-dequeue responses))
             (status (nrepl-dict-get response "status"))
             (id (nrepl-dict-get response "id"))
             (handler (process-get process 'handler)))
        (cond
         ((equal id "1")
          (if (member "done" status)
              (progn
                (process-put process 'handler nil)
                (unwind-protect (funcall handler response) (delete-process process)))
            (funcall handler response)))
         ((and (equal id "2") (member "interrupt-id-mismatch" status))
          (message "Live Coil could not interrupt that request")))))))

(defun live-coil--sentinel (process _event)
  (unless (process-live-p process)
    (when-let ((project (process-get process 'project)))
      (setf (live-coil--project-pending project)
            (delq process (live-coil--project-pending project))))
    (when-let ((handler (process-get process 'handler)))
      (process-put process 'handler nil)
      (funcall handler
               (list 'dict "status" '("transport-error" "done")
                     "err" (or (process-get process 'failure)
                               "Connection closed before the runtime answered."))))))

(defun live-coil--send (port fields handler &optional project description)
  ;; Requests have their own sockets. A waiting edit must leave a way to
  ;; submit the definition that unblocks it.
  (let ((process (make-network-process
                  :name "live-coil-request" :host "127.0.0.1" :service port
                  :coding 'utf-8-unix :noquery t
                  :filter #'live-coil--filter :sentinel #'live-coil--sentinel)))
    (process-put process 'input (queue-create))
    (process-put process 'responses (nrepl-response-queue))
    (process-put process 'handler handler)
    (when project
      (process-put process 'project project)
      (process-put process 'description description)
      (push process (live-coil--project-pending project)))
    (condition-case err
        (process-send-string process (nrepl-bencode (append '(dict "id" "1") fields)))
      (error
       (process-put process 'handler nil)
       (delete-process process)
       (signal (car err) (cdr err))))
    process))

(defun live-coil--verify (project port)
  "Check PORT speaks this runtime's protocol before selecting it."
  (let* ((response nil)
         (process (live-coil--send port '("op" "describe")
                                   (lambda (reply) (setq response reply))))
         (deadline (+ (float-time) 2)))
    (unwind-protect
        (while (and (not response) (process-live-p process) (< (float-time) deadline))
          (accept-process-output process 0.05))
      (process-put process 'handler nil)
      (when (process-live-p process) (delete-process process)))
    (let ((ops (and response (nrepl-dict-get response "ops"))))
      (unless (and ops (nrepl-dict-get ops "sync") (nrepl-dict-get ops "eval"))
        (user-error "Port %d did not describe a live-coil-2 runtime" port)))
    (setf (live-coil--project-port project) port)
    (dolist (buffer (buffer-list))
      (with-current-buffer buffer
        (live-coil--enable-for-project project)))
    (force-mode-line-update t)
    port))

(defun live-coil--connect (project port)
  (condition-case err
      (live-coil--verify project port)
    (file-error (user-error "Cannot connect to Live Coil on port %d (%s)"
                            port (error-message-string err)))))

;;;###autoload
(defun live-coil-connect (&optional port)
  "Attach to the local runtime.  With a prefix, prompt for PORT."
  (interactive (list (when current-prefix-arg (read-number "Live Coil port: "))))
  (let* ((project (live-coil--project))
         (port (or port (live-coil--read-port project)
                   (read-number "Live Coil port: "))))
    (unless (and (integerp port) (<= 1 port 65535))
      (user-error "Enter a port between 1 and 65535"))
    (live-coil--connect project port)
    (when (derived-mode-p 'coil-mode) (live-coil-mode 1))
    (live-coil--pop-repl project)))

(defun live-coil--port (project)
  (or (live-coil--project-port project)
      (when-let ((port (live-coil--read-port project)))
        (live-coil--connect project port))
      (user-error "Use M-x live-coil-jack-in or M-x live-coil-connect first")))

(defun live-coil--build-arguments (root)
  (or live-coil-build-arguments
      (let ((manifest (expand-file-name "Coil.toml" root)))
        (when (file-readable-p manifest)
          (with-temp-buffer
            (insert-file-contents manifest)
            (when (re-search-forward "^[ \t]*\\[profile\\.live\\][ \t]*\\(?:#.*\\)?$" nil t)
              '("--profile" "live")))))))

(defun live-coil--enable-for-project (&optional project)
  (when (and (eq major-mode 'coil-mode) buffer-file-name
             (not (file-remote-p buffer-file-name)))
    (let* ((root (file-name-as-directory (file-truename (coil-project-root))))
           (selected (gethash root live-coil--projects)))
      (when (and selected (if project (eq project selected)
                            (live-coil--project-port selected)))
        (live-coil-mode 1)))))

(add-hook 'coil-mode-hook #'live-coil--enable-for-project)

(defconst live-coil--locations
  '(live-coil-source "^[ \t]*--> \\(.+\\.coil\\):\\([0-9]+\\):\\([0-9]+\\)" 1 2 3))

(defun live-coil--compilation-buffer (buffer root)
  (with-current-buffer buffer
    (compilation-mode)
    (setq default-directory root)
    (setq-local compilation-error-regexp-alist-alist
                (cons live-coil--locations compilation-error-regexp-alist-alist))
    (setq-local compilation-error-regexp-alist
                (cons 'live-coil-source compilation-error-regexp-alist)))
  buffer)

(defun live-coil--launch (project executable log origin)
  (let* ((default-directory (live-coil--project-root project))
         (file (live-coil--port-file project))
         (before (file-attributes file))
         (deadline (+ (float-time) live-coil-startup-timeout))
         (program
          (make-process
           :name "live-coil-program" :buffer log :command (list executable)
           :connection-type 'pipe :noquery t
           :sentinel
           (lambda (process event)
             (unless (process-live-p process)
               (when (eq process (live-coil--project-program project))
                 (setf (live-coil--project-program project) nil
                       (live-coil--project-port project) nil)
                 (force-mode-line-update t)
                 (message "Live Coil program %s" (string-trim event)))
               (when (buffer-live-p log)
                 (with-current-buffer log
                   (let ((inhibit-read-only t))
                     (goto-char (point-max))
                     (insert "\nProgram " event)))))))))
    (setf (live-coil--project-program project) program)
    (letrec ((poll
              (lambda ()
                (when (and (eq program (live-coil--project-program project))
                           (process-live-p program))
                  (let ((port (and (not (equal before (file-attributes file)))
                                   (live-coil--read-port project))))
                    (cond
                     (port
                      (condition-case err
                          (progn
                            (live-coil--connect project port)
                            (live-coil--pop-repl project origin))
                        (error (message "%s" (error-message-string err))
                               (display-buffer log))))
                     ((< (float-time) deadline) (run-at-time 0.1 nil poll))
                     (t (display-buffer log)
                        (message "Live Coil did not publish a port. See the program log."))))))))
      (run-at-time 0.1 nil poll))))

;;;###autoload
(defun live-coil-jack-in ()
  "Build with compiler state, run the program, and open its live REPL."
  (interactive)
  (let* ((project (live-coil--project))
         (default-directory (live-coil--project-root project))
         (origin (current-buffer))
         (port (or (live-coil--project-port project) (live-coil--read-port project))))
    (when (derived-mode-p 'coil-mode) (live-coil-mode 1))
    (if (and port (condition-case nil (live-coil--verify project port) (file-error nil)))
        (live-coil--pop-repl project)
      (when (or (process-live-p (live-coil--project-build project))
                (process-live-p (live-coil--project-program project)))
        (user-error "Live Coil already has a build or program running. See C-c L o"))
      (unless (file-exists-p (expand-file-name "Coil.toml"))
        (user-error "Jack-in needs a Coil.toml project"))
      (let* ((compiler (or (executable-find coil-program)
                           (user-error "Cannot find Coil executable %s" coil-program)))
             (directory (expand-file-name "build/emacs-live/"))
             (executable (expand-file-name "program" directory))
             (log (get-buffer-create (live-coil--buffer-name project "log")))
             (command (append (list compiler "build" "-o" executable
                                    "--emit-state" (concat executable ".state"))
                              (live-coil--build-arguments default-directory))))
        (make-directory directory t)
        (setf (live-coil--project-log project) log
              (live-coil--project-port project) nil)
        (live-coil--compilation-buffer log default-directory)
        (with-current-buffer log
          (let ((inhibit-read-only t))
            (erase-buffer)
            (insert (mapconcat #'shell-quote-argument command " ") "\n\n")))
        (setf (live-coil--project-build project)
              (make-process
               :name "live-coil-build" :buffer log :command command
               :connection-type 'pipe :noquery t
               :sentinel
               (lambda (process event)
                 (unless (process-live-p process)
                   (when (eq process (live-coil--project-build project))
                     (setf (live-coil--project-build project) nil)
                     (if (and (eq 'exit (process-status process))
                              (zerop (process-exit-status process)))
                         (condition-case err
                             (live-coil--launch project executable log origin)
                           (error (display-buffer log)
                                  (message "%s" (error-message-string err))))
                       (message "Live Coil build %s" (string-trim event))
                       (display-buffer log)))))))
        (display-buffer log)))))

(defun live-coil-log ()
  "Show this project's build and application output."
  (interactive)
  (if-let ((log (live-coil--project-log (live-coil--project))))
      (pop-to-buffer log)
    (user-error "This project has no Emacs launch log")))

(defun live-coil-quit ()
  "Disconnect and stop this project's Emacs-launched build or program."
  (interactive)
  (let ((project (live-coil--project)))
    (dolist (process (append (live-coil--project-pending project)
                             (list (live-coil--project-build project)
                                   (live-coil--project-program project))))
      (when (process-live-p process)
        (process-put process 'handler nil)
        (delete-process process)))
    (setf (live-coil--project-port project) nil
          (live-coil--project-build project) nil
          (live-coil--project-program project) nil
          (live-coil--project-pending project) nil)
    (force-mode-line-update t)
    (message "Live Coil disconnected")))

(defun live-coil--repl (project)
  (or (and (buffer-live-p (live-coil--project-repl project))
           (live-coil--project-repl project))
      (let ((buffer (get-buffer-create (live-coil--buffer-name project "REPL"))))
        (with-current-buffer buffer
          (live-coil-repl-mode)
          (setq default-directory (live-coil--project-root project))
          (setq live-coil--repl-project project)
          (let ((inhibit-read-only t))
            (insert (propertize "Live Coil · RET evaluates · M-p/M-n history · C-c C-z returns to source\n\n"
                                'read-only t 'face 'shadow)))
          (live-coil--insert-prompt))
        (setf (live-coil--project-repl project) buffer))))

(defun live-coil--insert-prompt ()
  (let ((inhibit-read-only t))
    (goto-char (point-max))
    (let ((start (point)))
      (insert (propertize (concat (or live-coil--module "live") "> ")
                          'read-only t 'rear-nonsticky t 'face 'font-lock-keyword-face))
      (setq live-coil--prompt (copy-marker start t)
            live-coil--input (copy-marker (point))))))

(defun live-coil--set-module (module)
  (unless (equal module live-coil--module)
    (let ((inhibit-read-only t))
      (save-excursion
        (goto-char live-coil--prompt)
        (delete-region live-coil--prompt live-coil--input)
        (let ((start (point))
              (prompt (concat (or module "live") "> ")))
          (insert (propertize prompt 'read-only t 'rear-nonsticky t
                              'face 'font-lock-keyword-face))
          (set-marker live-coil--prompt start)
          (set-marker live-coil--input (point))))
      (setq live-coil--module module))))

(defun live-coil--pop-repl (project &optional origin)
  (let* ((origin (or origin (current-buffer)))
         (module (when (buffer-live-p origin)
                   (with-current-buffer origin
                     (when (eq major-mode 'coil-mode) (coil-buffer-module)))))
         (repl (live-coil--repl project)))
    (with-current-buffer repl
      (when module
        (setq live-coil--source origin)
        (live-coil--set-module module)))
    (pop-to-buffer repl '((display-buffer-reuse-window display-buffer-below-selected)
                         (window-height . 0.36)))))

(defun live-coil--transcript (project text face)
  (with-current-buffer (live-coil--repl project)
    (let ((inhibit-read-only t))
      (save-excursion
        (goto-char live-coil--prompt)
        (insert (propertize (if (string-suffix-p "\n" text) text (concat text "\n"))
                            'read-only t 'rear-nonsticky t 'face face))))))

(defun live-coil--diagnostic (project text category)
  (let ((buffer (get-buffer-create (live-coil--buffer-name project "diagnostics"))))
    (live-coil--compilation-buffer buffer (live-coil--project-root project))
    (with-current-buffer buffer
      (let ((inhibit-read-only t))
        (erase-buffer)
        (insert text)
        (goto-char (point-min))))
    (display-buffer buffer)
    (message "Live Coil %s" (or category "request failed"))))

(defun live-coil--request (project fields &optional marker description)
  (let* ((port (live-coil--port project))
         (operation (cadr fields))
         (project-root (live-coil--project-root project))
         (default-directory project-root)
         (process
          (condition-case err
              (live-coil--send
               port fields
               (lambda (reply)
                 (let ((status (nrepl-dict-get reply "status"))
                       (value (nrepl-dict-get reply "value"))
                       (out (nrepl-dict-get reply "out"))
                       (err (nrepl-dict-get reply "err"))
                       (category (nrepl-dict-get reply "ex")))
                   (when out (live-coil--transcript project out 'default))
                   (when err
                     (live-coil--transcript project err
                                            (if (member "done" status) 'error 'warning))
                     (if (cl-intersection status '("eval-error" "transport-error") :test #'equal)
                         (live-coil--diagnostic project err category)
                       (unless (member "done" status)
                         (message "Live Coil %s is still running. See the REPL for details." operation))))
                   (when value
                     (live-coil--transcript project (concat "=> " value) 'success)
                     (when (and marker (marker-buffer marker))
                       (with-current-buffer (marker-buffer marker)
                         (when (eq marker live-coil--result-marker)
                           (coil--show-overlay value 'success marker))))
                     (message "Live Coil %s" (coil--elide value 160)))
                   (when (member "interrupted" status)
                     (message "Live Coil %s interrupted" operation))
                   (when (member "unknown-op" status)
                     (live-coil--diagnostic project
                                            (format "The runtime does not support %s." operation)
                                            "unsupported operation"))
                   (when (and (member "transport-error" status)
                              (eql port (live-coil--project-port project)))
                     (setf (live-coil--project-port project) nil)
                     (force-mode-line-update t))))
               project (or description operation))
            (file-error
             (setf (live-coil--project-port project) nil)
             (force-mode-line-update t)
             (user-error "%s" (error-message-string err))))))
    (when description
      (live-coil--transcript project description 'shadow))
    (message "Live Coil %s submitted" operation)
    process))

(defun live-coil-interrupt (&optional runtime)
  "Interrupt a pending request.  With a prefix, interrupt the runtime's compile."
  (interactive "P")
  (let ((project (live-coil--project)))
    (if runtime
        (live-coil--send (live-coil--port project) '("op" "interrupt")
                         (lambda (reply)
                           (message "Live Coil %s"
                                    (if (member "session-idle" (nrepl-dict-get reply "status"))
                                        "has no compile to interrupt"
                                      (or (nrepl-dict-get reply "err") "interrupt acknowledged")))))
      (let* ((choices (cl-loop for process in (live-coil--project-pending project)
                               for index from 1
                               when (process-live-p process)
                               collect (cons (format "%d  %s" index
                                                     (process-get process 'description))
                                             process)))
             (process (if (cdr choices)
                          (cdr (assoc (completing-read "Interrupt request: " choices nil t)
                                      choices))
                        (cdar choices))))
        (unless (and process (process-live-p process))
          (user-error "No selected Live Coil request is pending"))
        (process-send-string process
                             (nrepl-bencode '(dict "op" "interrupt" "interrupt-id" "1" "id" "2")))
        (message "Live Coil interrupt requested")))))

(defun live-coil--source-eval (start end)
  (save-restriction
    (widen)
    (let* ((module (or (coil-buffer-module) (user-error "This buffer needs a Coil module declaration")))
           (code (buffer-substring-no-properties start end))
           (line (line-number-at-pos start))
           (column (1+ (string-bytes (buffer-substring-no-properties
                                      (save-excursion (goto-char start) (line-beginning-position))
                                      start))))
           (file (or buffer-file-name (buffer-name)))
           (marker (copy-marker end)))
      (save-excursion
        (goto-char start)
        (while (progn (forward-comment (point-max)) (< (point) end))
          (when (looking-at "(\\s-*module\\_>")
            (user-error "Select forms within the module to evaluate"))
          (forward-sexp)
          (when (> (point) end) (user-error "Select complete Coil forms"))))
      (when (string-blank-p code) (user-error "There is no Coil form to evaluate"))
      (setq live-coil--result-marker marker)
      (live-coil--request (live-coil--project)
                          (list "op" "eval" "ns" module "file" file
                                "line" line "column" column "code" code)
                          marker (format "%s:%d  %s" file line (coil--elide code 100))))))

(defun live-coil-eval-defun ()
  "Evaluate the Coil top-level form at point in the running program."
  (interactive)
  (pcase-let ((`(,start . ,end) (coil-toplevel-bounds)))
    (live-coil--source-eval start end)))

(defun live-coil-eval-last-sexp ()
  "Evaluate the Coil form before point against the running program."
  (interactive)
  (pcase-let ((`(,start . ,end) (coil--last-sexp-bounds)))
    (live-coil--source-eval start end)))

(defun live-coil-eval-region (start end)
  "Send the selected Coil form or explicit batch to the running program."
  (interactive
   (if (use-region-p)
       (list (region-beginning) (region-end))
     (user-error "Select the forms to submit")))
  (live-coil--source-eval start end))

(defun live-coil-sync-file (&optional retry)
  "Sync this saved source file.  With a prefix, retry cancelled edits."
  (interactive "P")
  (unless buffer-file-name (user-error "Open a Coil source file to sync it"))
  (when (buffer-modified-p) (user-error "Save the file before syncing it"))
  (live-coil--request (live-coil--project)
                      (append (list "op" "sync" "file" (file-truename buffer-file-name))
                              (when retry '("retry" "1")))))

(defun live-coil-sync (&optional retry)
  "Sync the project's saved files.  With a prefix, retry cancelled edits."
  (interactive "P")
  (live-coil--request (live-coil--project)
                      (if retry '("op" "sync" "retry" "1") '("op" "sync"))))

(defun live-coil-hold ()
  "Ask the runtime to hold changes to saved files for an atomic land."
  (interactive)
  (live-coil--request (live-coil--project) '("op" "hold")))

(defun live-coil-land (&optional retry)
  "Land the held changes.  With a prefix, retry cancelled edits."
  (interactive "P")
  (live-coil--request (live-coil--project)
                      (if retry '("op" "land" "retry" "1") '("op" "land"))))

(defun live-coil-switch ()
  "Switch between the project's REPL and Coil source."
  (interactive)
  (if (derived-mode-p 'live-coil-repl-mode)
      (if (buffer-live-p live-coil--source)
          (pop-to-buffer live-coil--source)
        (user-error "Open a Coil source buffer and switch to the REPL from there"))
    (live-coil--port (live-coil--project))
    (live-coil--pop-repl (live-coil--project))))

(defun live-coil-repl-set-module (module)
  "Use MODULE for new REPL input.  An empty name uses the server module."
  (interactive (list (read-string "Coil module: " live-coil--module)))
  (live-coil--set-module (unless (string-blank-p module) module)))

(defun live-coil-repl-return ()
  "Send complete Coil input.  Continue incomplete input on a new line."
  (interactive)
  (let ((code (buffer-substring-no-properties live-coil--input (point-max))))
    (unless (string-blank-p code)
      (if (let ((state (parse-partial-sexp live-coil--input (point-max))))
            (or (> (car state) 0) (nth 3 state)))
          (save-restriction
            (narrow-to-region live-coil--input (point-max))
            (goto-char (point-max))
            (newline-and-indent))
        (live-coil--request live-coil--repl-project
                            (append (list "op" "eval" "code" code)
                                    (when live-coil--module (list "ns" live-coil--module))))
        (push code live-coil--history)
        (setq live-coil--history-index -1 live-coil--history-draft nil)
        (let ((inhibit-read-only t))
          (goto-char (point-max))
          (insert "\n")
          (add-text-properties live-coil--input (point)
                               '(read-only t rear-nonsticky t)))
        (live-coil--insert-prompt)))))

(defun live-coil-repl-history (step)
  "Move STEP entries through REPL history, preserving the draft input."
  (let ((index (+ live-coil--history-index step)))
    (when (<= -1 index (1- (length live-coil--history)))
      (when (= live-coil--history-index -1)
        (setq live-coil--history-draft
              (buffer-substring-no-properties live-coil--input (point-max))))
      (setq live-coil--history-index index)
      (delete-region live-coil--input (point-max))
      (goto-char (point-max))
      (insert (or (if (= index -1) live-coil--history-draft
                    (nth index live-coil--history)) "")))))

(defvar live-coil-command-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "j") #'live-coil-jack-in)
    (define-key map (kbd "c") #'live-coil-connect)
    (define-key map (kbd "q") #'live-coil-quit)
    (define-key map (kbd "o") #'live-coil-log)
    (define-key map (kbd "s") #'live-coil-sync)
    (define-key map (kbd "h") #'live-coil-hold)
    (define-key map (kbd "l") #'live-coil-land)
    map))

(defvar live-coil-mode-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "C-c L") live-coil-command-map)
    (define-key map (kbd "C-c M-j") #'live-coil-jack-in)
    (define-key map (kbd "C-M-x") #'live-coil-eval-defun)
    (define-key map (kbd "C-c C-c") #'live-coil-eval-defun)
    (define-key map (kbd "C-x C-e") #'live-coil-eval-last-sexp)
    (define-key map (kbd "C-c C-e") #'live-coil-eval-last-sexp)
    (define-key map (kbd "C-c C-x") #'live-coil-eval-region)
    (define-key map (kbd "C-c C-k") #'live-coil-sync-file)
    (define-key map (kbd "C-c C-b") #'live-coil-interrupt)
    (define-key map (kbd "C-c C-z") #'live-coil-switch)
    (define-key map (kbd "C-c C-q") #'live-coil-quit)
    map))

;;;###autoload
(define-minor-mode live-coil-mode
  "Send Coil evaluation commands to a running live-coil-2 project."
  :lighter (:eval (if (ignore-errors (live-coil--project-port (live-coil--project)))
                      " Live↔" " Live"))
  :keymap live-coil-mode-map)

(easy-menu-define live-coil-menu live-coil-mode-map "Live Coil menu"
  '("Live Coil"
    ["Jack in" live-coil-jack-in t]
    ["Connect" live-coil-connect t]
    ["Switch to REPL" live-coil-switch t]
    ["Evaluate form" live-coil-eval-defun t]
    ["Evaluate region" live-coil-eval-region (use-region-p)]
    ["Sync this saved file" live-coil-sync-file buffer-file-name]
    ["Sync saved files" live-coil-sync t]
    ["Hold saved edits" live-coil-hold t]
    ["Land held edits" live-coil-land t]
    ["Interrupt request" live-coil-interrupt t]
    ["Build and program log" live-coil-log t]
    ["Quit connection" live-coil-quit t]))

(defvar live-coil-repl-mode-map
  (let ((map (make-sparse-keymap)))
    (set-keymap-parent map coil-mode-map)
    (define-key map (kbd "RET") #'live-coil-repl-return)
    (define-key map (kbd "C-x C-e") #'live-coil-repl-return)
    (define-key map (kbd "C-c C-e") #'live-coil-repl-return)
    (define-key map (kbd "C-M-x") #'live-coil-repl-return)
    (define-key map (kbd "C-c C-c") #'live-coil-repl-return)
    (define-key map (kbd "C-c C-k") #'live-coil-sync)
    (define-key map (kbd "C-c M-j") #'live-coil-jack-in)
    (define-key map (kbd "M-p") (lambda () (interactive) (live-coil-repl-history 1)))
    (define-key map (kbd "M-n") (lambda () (interactive) (live-coil-repl-history -1)))
    (define-key map (kbd "C-c C-n") #'live-coil-repl-set-module)
    (define-key map (kbd "C-c C-z") #'live-coil-switch)
    (define-key map (kbd "C-c C-b") #'live-coil-interrupt)
    (define-key map (kbd "C-c C-q") #'live-coil-quit)
    (define-key map (kbd "C-c L") live-coil-command-map)
    map))

(define-derived-mode live-coil-repl-mode coil-mode "Live Coil REPL"
  "Interactive input and output for a running Coil program."
  (when (bound-and-true-p flymake-mode) (flymake-mode -1))
  (setq-local buffer-undo-list t))

(provide 'live-coil)
;;; live-coil.el ends here
