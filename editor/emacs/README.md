# Live Coil in Emacs

Use the existing Coil major mode and CIDER's `nrepl-client` library. Add this
directory and Coil's `src/tooling/editors/emacs` to `load-path`, then load
`live-coil`.

```elisp
(add-to-list 'load-path "/path/to/coil/src/tooling/editors/emacs")
(add-to-list 'load-path "/path/to/live-coil-2/editor/emacs")
(require 'live-coil)
```

Open a `.coil` file in a live project and run **M-x live-coil-jack-in**.
Emacs builds with compiler state, launches the application in its project
directory, and opens the project's REPL below the source. If the project has
a `[profile.live]`, jack-in selects it. Set `live-coil-build-arguments`
as a directory-local variable for custom build arguments. For a project that
already imports and starts `live`, the ordinary project build works too.

For a running application, **M-x live-coil-connect** consumes its project-root
`.nrepl-port`. Use a prefix argument to enter a port explicitly, such as when
the application runs from a build directory. Each project has its own REPL
and request history. The source buffer's `(module …)` selects the context for
source evaluations and for the prompt when you switch to the REPL.

| Key | Action |
| --- | --- |
| `C-c M-j` | Jack in from a source buffer with Live Coil mode enabled |
| `C-c C-c` or `C-M-x` | Evaluate the enclosing top-level form |
| `C-x C-e` or `C-c C-e` | Evaluate the form immediately before point |
| `C-c C-x` | Send the selected forms as an explicit batch |
| `C-c C-z` | Switch between source and the REPL |
| `C-c C-k` | Sync the current saved file |
| `C-c L s` | Sync all saved project files |
| `C-c L h` / `C-c L l` | Hold or land changes across saves |
| `C-c C-b` | Interrupt a pending request. With a prefix, interrupt the runtime's current compile |
| `C-c L o` | Open the build and program log |
| `C-c C-q` | Disconnect. Also stops the application if Emacs launched it |

Source evaluations send the text at point immediately, including unsaved
changes. Sync sends the runtime a request to reconcile files on disk.
The application's `LIVE_WATCH` setting still controls automatic file watching.
Use `C-u` before sync or land to retry forms cancelled by an interrupt.

The result appears inline and in the REPL transcript. Diagnostics preserve
Coil's text and location. Use `M-g n` (`next-error`) or visit a location
with `RET` in the diagnostics buffer. Application stdout and stderr from a
jack-in are in the program log.

In the REPL, `RET` submits input or continues an unfinished form. `M-p`
and `M-n` navigate input history. `C-c C-n` changes the module for
expressions entered at the prompt. Coil source keeps its normal editing
support, including Flymake, docs, completion, and xref.
