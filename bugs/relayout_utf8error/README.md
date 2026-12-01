# Every struct relayout in an adopted session fails on coil 069581e7

`python3 probe.py WORKDIR eval|evalmain|sync` builds a two-file live program
(main.coil, app/util.coil), starts it, and changes a struct three ways: by
eval in the struct's module, by eval of a struct new to `main`, and by a sync
of app/util.coil. Each is refused by the compiler:

    error: in transform 'live.lower': an impl of coil.str is in no form of the
    program as it is read: (impl Eq Utf8Error (= [(left (ref Utf8Error)) …

The message is meta.loom `reading_of` (via program_reading: meta/program-modules
or meta/definitions-of-kind). Round 43 on b08251ab had none of these.
