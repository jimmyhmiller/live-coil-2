# `primitive/warn` and `primitive/report` do not copy their message

A checker builds its message in a buffer, warns with it, and frees the buffer.
The diagnostic is printed later, from the freed memory.

    coil check warn_freed.coil

Expected, and what coil-reference prints:

    warning: the message this checker built, all of it as it was written

coil a2790fe7 prints as many bytes of whatever is there by then. With the
`free!` taken out, it prints the message. `primitive/report` is the same.
