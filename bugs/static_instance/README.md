# A generic's storage for an instance is lost when the instance's type is laid out anew

`(defn cell [T] [] (-> (ptr i64)) (primitive/alloc-static i64))` has storage for
each instance. A session stores 42 in `(cell [P])`, then retires `P` and declares
it again with another field. `(cell [P])` is other storage after that, and holds 0.

    coil run static_instance.coil

coil-reference prints `after, want 42: 42`; coil ce048b48 prints `after, want 42: 0`.

live keeps the address of each instance of a live generic in such storage. A
function value of an instance, kept by the program, calls the code it holds: after
the layout it is the storage nothing writes any more. The value goes on in the
code as it was, compiled for the struct as it was, with nothing said
(`tests/running/generic_instances.py`).
