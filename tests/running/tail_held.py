#!/usr/bin/env python3
"""A thread holds a pointer into what an edit lays out anew, and what gave it the pointer
called in tail position, so nothing of that is on its stack (research round 73,
c93we5xnhss): the edit waits for it, and what the thread writes is kept. A thread that can
hold nothing of it is not waited for, whoever else calls the function it is in.

    tests/running/tail_held.py [--release] [NAME…]     (compiler from $COIL, else `coil`)

Exit 0 when each holds.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.time" :as time)
(import "coil.var" :use *)
(defstruct P [(x i64) (y i64)])
(defstruct R [(fd i64) (pos i64)])
(def p (var-static P (P :x 1 :y 2)))
(def n (var-static i64 7))
(const TWICE 2)
(const FOUR (* TWICE 2))
(def r (var-static R (R :fd 1 :pos 0)))
(def buf (Var :cell (primitive/alloc-static (array u8 64))))
(def go (var-static i64 0))
(def seen (var-static i64 0))
(defn yp [] (-> (ptr i64)) (primitive/field (.cell p) y))
(defn bytes [] (-> (ptr u8)) (primitive/cast (ptr u8) (.cell buf)))
(defn y-now [] (-> i64) (.y (.cell p)))
(defn n-now [] (-> i64) (primitive/load (.cell n)))
(defn held [] (-> i64) (live/blocking (match (time/Duration::millis NAP) (Ok [d] (do (time/sleep d) 0)) (Err [_] 0))))
MORE
(defn step [] (-> i64) (if (= (primitive/load (.cell go)) 1) (do (primitive/store! (.cell go) 2) (primitive/store! (.cell seen) WORK) 0) 0))
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop (live/steady (step)) (match (time/Duration::millis 5) (Ok [d] (time/sleep d)) (Err [_] 0)))
  0)
"""

ANEW = "(defstruct P [(z i64 :default 77) (x i64) (y i64)])"
WRITE = "(do (held) (primitive/store! q 50) (primitive/load q))"

AT = ("(def at (var-static (ptr i64) (primitive/cast (ptr i64) 0)))\n"
      "(defn fill [] (-> i64) (do (primitive/store! (.cell at) (yp)) 0))\n")

# name, what is defined, what the thread runs, the edit, and what is asked after it and is to be 50;
# None: the edit is to land while the thread is in its call
CASES = [
    ("a pointer to a field", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (g (yp)))", "(work)", ANEW, "(y-now)"),
    ("one made where it is given", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (g (primitive/field (.cell p) y)))", "(work)", ANEW, "(y-now)"),
    ("handed on by another function", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn on [(q (ptr i64))] (-> i64) (g q))\n(defn work [] (-> i64) (on (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a method", f"(defstruct M [(k i64)])\n(impl M (put [(self (ptr M)) (q (ptr i64))] (-> i64) {WRITE}))\n(def m (var-static M (M :k 1)))\n(defn work [] (-> i64) (put (.cell m) (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a method of a trait object", f"(deftrait Put [Self] (put [(self (ptr Self)) (q (ptr i64))] (-> i64)))\n(defstruct M [(k i64)])\n(impl Put M (put [(self (ptr M)) (q (ptr i64))] (-> i64) {WRITE}))\n(def m (var-static M (M :k 1)))\n(defn at [(d (dyn Put)) (q (ptr i64))] (-> i64) (put d q))\n(defn work [] (-> i64) (at (primitive/make-dyn Put (.cell m)) (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a method of a generic's type parameter", f"(deftrait Put [Self] (put [(self (ptr Self)) (q (ptr i64))] (-> i64)))\n(defstruct M [(k i64)])\n(impl Put M (put [(self (ptr M)) (q (ptr i64))] (-> i64) {WRITE}))\n(def m (var-static M (M :k 1)))\n(defn at [(T Put)] [(d (ptr T)) (q (ptr i64))] (-> i64) (put d q))\n(defn work [] (-> i64) (at (.cell m) (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a method of a trait, called directly", f"(deftrait Put [Self] (put [(self (ptr Self)) (q (ptr i64))] (-> i64)))\n(defstruct M [(k i64)])\n(impl Put M (put [(self (ptr M)) (q (ptr i64))] (-> i64) {WRITE}))\n(def m (var-static M (M :k 1)))\n(defn work [] (-> i64) (put (.cell m) (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a method of a number", f"(impl i64 (put [(self i64) (q (ptr i64))] (-> i64) {WRITE}))\n(defn work [] (-> i64) (put 3 (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a method of an option", f"(deftrait Put [Self] (put [(self Self) (q (ptr i64))] (-> i64)))\n(impl Put (Option i32) (put [(self (Option i32)) (q (ptr i64))] (-> i64) {WRITE}))\n(defn work [] (-> i64) (put (Some (: 1 i32)) (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a method of a pointer, its name with __ in it", f"(deftrait Put [Self] (put__it [(self Self) (q (ptr i64))] (-> i64)))\n(impl Put (ptr i32) (put__it [(self (ptr i32)) (q (ptr i64))] (-> i64) {WRITE}))\n(defn work [] (-> i64) (put__it (primitive/cast (ptr i32) (bytes)) (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a blanket impl's method", f"(deftrait Sh [Self] (sh [(self Self)] (-> i64)))\n(defstruct Sq [(k i32)])\n(impl Sh Sq (sh [(self Sq)] (-> i64) 1))\n(deftrait Put [Self] (put [(self Self) (q (ptr i64))] (-> i64)))\n(impl [(T Sh)] Put T (put [(self T) (q (ptr i64))] (-> i64) {WRITE}))\n(defn work [] (-> i64) (put (Sq :k (: 1 i32)) (yp)))", "(work)", ANEW, "(y-now)"),
    ("through a function pointer a global keeps", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(def kept (var-static (fnptr (cc/C) [(ptr i64)] i64) (primitive/fnptr-of g)))\n(defn work [] (-> i64) (primitive/call-ptr (get kept) (yp)))", "(work)", ANEW, "(y-now)"),
    ("through a pointer to a defn* a global keeps", f"(defn* g :cc (cc/C) [(q (ptr i64))] (-> i64) {WRITE})\n(def kept (var-static (fnptr (cc/C) [(ptr i64)] i64) (primitive/fnptr-of g)))\n(defn work [] (-> i64) (primitive/call-ptr (get kept) (yp)))", "(work)", ANEW, "(y-now)"),
    ("in a match's arm", f"(defsum S (A [(k i64)]) (B))\n(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn at [(s S)] (-> i64) (match s (A [_] (g (yp))) (B [] 0)))\n(defn work [] (-> i64) (at (A :k 1)))", "(work)", ANEW, "(y-now)"),
    ("in a loop's break", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (loop (break (g (yp)))))", "(work)", ANEW, "(y-now)"),
    ("to an owner's drop, which runs last", f"(defstruct G [(q (ptr i64))])\n(impl Drop G (drop [(self (mut G))] (-> void) (do (held) (primitive/store! (.q self) 50) (do))))\n(defn over [(g G)] (-> void) (do))\n(defn give [] (-> void) (over (G :q (yp))))\n(defn work [] (-> i64) (do (give) (y-now)))", "(work)", ANEW, "(y-now)"),
    ("to the drop of what an Rc has, which runs last", f"(import \"coil.rc\" :use *)\n(defstruct G [(q (ptr i64))])\n(impl Drop G (drop [(self (mut G))] (-> void) (do (held) (primitive/store! (.q self) 50) (do))))\n(defn over [(r (Option (Rc G)))] (-> void) (do))\n(defn give [] (-> void) (over (Rc::new (G :q (yp)))))\n(defn work [] (-> i64) (do (give) (y-now)))", "(work)", ANEW, "(y-now)"),
    ("in a defer", f"(defn g [(q (ptr i64))] (-> void) (do (held) (primitive/store! q 50) (do)))\n(defn give [] (-> void) (do (defer (g (yp))) (do)))\n(defn work [] (-> i64) (do (give) (y-now)))", "(work)", ANEW, "(y-now)"),
    ("under a condition, with another after it", f"(defn g [(q (ptr i64))] (-> void) (do (held) (primitive/store! q 50) (do)))\n(defn give [(c bool)] (-> void) (do (when c (g (yp))) (when (not c) (g (.cell n)))))\n(defn work [] (-> i64) (do (give true) (y-now)))", "(work)", ANEW, "(y-now)"),
    ("with something after it that comes to nothing", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (- (+ (g (yp)) 5) 5))", "(work)", ANEW, "(y-now)"),
    ("in structs that point at each other", f"(defstruct A [(b (ptr B)) (q (ptr i64))])\n(defstruct B [(a (ptr A)) (n i32)])\n(def a (Var :cell (primitive/alloc-static A)))\n(def b (Var :cell (primitive/alloc-static B)))\n(defn first [(x (ptr A))] (-> i64) 0)\n(defn link [] (-> (ptr B)) (do (set! (.q (.cell a)) (yp)) (set! (.a (.cell b)) (.cell a)) (.cell b)))\n(defn g [(x (ptr B))] (-> i64) (let [q (.q (.a x))] {WRITE}))\n(defn work [] (-> i64) (do (first (.cell a)) (g (link))))", "(work)", ANEW, "(y-now)"),
    ("to a generic, as its type argument", f"(defn g [T] [(v T) (k (fnptr (cc/C) [T] i64))] (-> i64) (do (held) (primitive/call-ptr k v)))\n(defn put [(q (ptr i64))] (-> i64) (do (primitive/store! q 50) (primitive/load q)))\n(defn work [] (-> i64) (g (yp) (primitive/fnptr-of put)))", "(work)", ANEW, "(y-now)"),
    ("to a function live leaves as it is", f"(defn* g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (g (yp)))", "(work)", ANEW, "(y-now)"),
    ("to a function it has the address of", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (primitive/call-ptr (primitive/fnptr-of g) (yp)))", "(work)", ANEW, "(y-now)"),
    ("in a struct it is given", f"(defstruct At [(q (ptr i64))])\n(defn g [(a At)] (-> i64) (let [q (.q a)] {WRITE}))\n(defn work [] (-> i64) (g (At :q (yp))))", "(work)", ANEW, "(y-now)"),
    ("the edit defines who gives it as well", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (g (yp)))", "(work)", "(defn work [] (-> i64) (+ 0 (g (yp))))\n" + ANEW, "(y-now)"),
    ("a pointer to a global defined again", f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn work [] (-> i64) (g (.cell n)))", "(work)", "(def n (var-static i64 9))", "(n-now)"),
    ("a buffer a holder is given too", "(defn rd [(b (ptr u8)) (k i64)] (-> i64) (held))\n(defn also [] (-> i64) (do (set! (.y (.cell p)) 3) (rd (bytes) 3)))", "(rd (bytes) 4)", ANEW, None),
    ("a slice a holder logs too", "(defn log [(s (slice u8))] (-> i64) (held))\n(defn also [] (-> i64) (do (set! (.y (.cell p)) 3) (log \"y\")))", '(log "hi")', ANEW, None),
    ("a generic at a number and at text", "(defn show [T] [(v T)] (-> i64) (held))\n(defn also [] (-> i64) (do (set! (.y (.cell p)) 3) (show 3)))", '(show "hi")', ANEW, None),
    ("by a generic defn*, to a method of its type parameter's trait", f"(deftrait Put [Self] (put [(self (ptr Self)) (q (ptr i64))] (-> i64)))\n(defstruct M [(k i64)])\n(impl Put M (put [(self (ptr M)) (q (ptr i64))] (-> i64) {WRITE}))\n(def m (var-static M (M :k 1)))\n(defn* on [(T Put)] [(v (ptr T)) (q (ptr i64))] (-> i64) (put v q))\n(defn work [] (-> i64) (on (.cell m) (yp)))", "(work)", ANEW, "(y-now)"),
    ("by a generic impl's method, to a method of its type parameter's trait", f"(deftrait Put [Self] (put [(self (ptr Self)) (q (ptr i64))] (-> i64)))\n(defstruct M [(k i64)])\n(impl Put M (put [(self (ptr M)) (q (ptr i64))] (-> i64) {WRITE}))\n(defstruct Box1 [T] [(v (ptr T))])\n(impl [(T Put)] (Box1 T) (hand [(self (Box1 T)) (q (ptr i64))] (-> i64) (put (.v self) q)))\n(def m (var-static M (M :k 1)))\n(defn work [] (-> i64) (hand (Box1 [M] :v (.cell m)) (yp)))", "(work)", ANEW, "(y-now)"),
    # it read the pointer from a global, whose type says nothing of P (c95pqqg6f9r)
    ("a copy of a pointer a global keeps", AT + f"(defn one [] (-> i64) (let [q (primitive/load (.cell at))] {WRITE}))", "(do (fill) (+ 0 (one)))", ANEW, "(y-now)"),
    ("a copy of one, given to another function", AT + f"(defn g [(q (ptr i64))] (-> i64) {WRITE})\n(defn one [] (-> i64) (g (primitive/load (.cell at))))", "(do (fill) (one))", ANEW, "(y-now)"),
    ("a copy of one, by another function that answers it", AT + f"(defn at-now [] (-> (ptr i64)) (primitive/load (.cell at)))\n(defn one [] (-> i64) (let [q (at-now)] {WRITE}))", "(do (fill) (+ 0 (one)))", ANEW, "(y-now)"),
    ("a copy of one in a struct a global keeps", f"(defstruct Cur [(k i64) (q (ptr i64))])\n(def cur (var-static Cur (Cur :k 0 :q (primitive/cast (ptr i64) 0))))\n(defn fill [] (-> i64) (do (set! (.q (.cell cur)) (yp)) 0))\n(defn one [] (-> i64) (let [q (.q (.cell cur))] {WRITE}))", "(do (fill) (+ 0 (one)))", ANEW, "(y-now)"),
    ("a copy of one into a global defined again", AT.replace("(yp)", "(.cell n)") + f"(defn one [] (-> i64) (let [q (primitive/load (.cell at))] {WRITE}))", "(do (fill) (+ 0 (one)))", "(def n (var-static i64 9))", "(n-now)"),
    # a method answers the pointer (c9rg5qfnu4z)
    ("given by a method of a number", "(deftrait Gt [Self] (gt [(s Self)] (-> (ptr i64))))\n(impl Gt i64 (gt [(s i64)] (-> (ptr i64)) (yp)))\n" + f"(defn one [] (-> i64) (let [q (gt 3)] {WRITE}))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("given by a method of a number, through another function", "(deftrait Gt [Self] (gt [(s Self)] (-> (ptr i64))))\n(impl Gt i64 (gt [(s i64)] (-> (ptr i64)) (yp)))\n(defn gt2 [] (-> (ptr i64)) (gt 3))\n" + f"(defn one [] (-> i64) (let [q (gt2)] {WRITE}))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("given by a bound's method", "(deftrait Gt [Self] (gt [(s Self)] (-> (ptr i64))))\n(defstruct M [(k i64)])\n(impl Gt M (gt [(s M)] (-> (ptr i64)) (yp)))\n(defn gb [(T Gt)] [(v T)] (-> (ptr i64)) (gt v))\n" + f"(defn one [] (-> i64) (let [q (gb (M :k 1))] {WRITE}))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("given by a trait object's method", "(deftrait Gp [Self] (gp [(s (ptr Self))] (-> (ptr i64))))\n(defstruct M [(k i64)])\n(impl Gp M (gp [(s (ptr M))] (-> (ptr i64)) (yp)))\n(def m (var-static M (M :k 1)))\n(defn at-it [(d (dyn Gp))] (-> (ptr i64)) (gp d))\n" + f"(defn one [] (-> i64) (let [q (at-it (primitive/make-dyn Gp (.cell m)))] {WRITE}))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("given by a method, read from a global", AT + "(deftrait Gt [Self] (gt [(s Self)] (-> (ptr i64))))\n(impl Gt i64 (gt [(s i64)] (-> (ptr i64)) (primitive/load (.cell at))))\n" + f"(defn one [] (-> i64) (let [q (gt 3)] {WRITE}))", "(do (fill) (+ 0 (one)))", ANEW, "(y-now)"),
    ("a (fn …) a global keeps, that reads a global itself", AT + f"(def kf (var-static (fnptr (cc/C) [] i64) (fn [] (-> i64) (let [q (primitive/load (.cell at))] {WRITE}))))", "(do (fill) (+ 0 (primitive/call-ptr (primitive/load (.cell kf)))))", ANEW, "(y-now)"),
    ("given by a defn*, read from a global", AT + f"(defn* rd [] (-> (ptr i64)) (primitive/load (.cell at)))\n(defn one [] (-> i64) (let [q (rd)] {WRITE}))", "(do (fill) (+ 0 (one)))", ANEW, "(y-now)"),
    ("a defn* that reads it from a global", AT + f"(defn* one [] (-> i64) (let [q (primitive/load (.cell at))] {WRITE}))", "(do (fill) (+ 0 (one)))", ANEW, "(y-now)"),
    # it was called through a pointer the program keeps, and who calls it names nothing (c9rg5qfnu4z)
    ("given through a function pointer a global keeps", "(def kf (var-static (fnptr (cc/C) [] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [] (ptr i64)))))\n(defn keep [] (-> i64) (do (primitive/store! (.cell kf) (primitive/fnptr-of yp)) 0))\n" + f"(defn one [] (-> i64) (let [q (primitive/call-ptr (primitive/load (.cell kf)))] {WRITE}))", "(do (keep) (+ 0 (one)))", ANEW, "(y-now)"),
    ("given through one, by another function", "(def kf (var-static (fnptr (cc/C) [] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [] (ptr i64)))))\n(defn keep [] (-> i64) (do (primitive/store! (.cell kf) (primitive/fnptr-of yp)) 0))\n(defn ask [] (-> (ptr i64)) (primitive/call-ptr (primitive/load (.cell kf))))\n" + f"(defn one [] (-> i64) (let [q (ask)] {WRITE}))", "(do (keep) (+ 0 (one)))", ANEW, "(y-now)"),
    ("given by a (fn …) a global keeps", "(def kf (var-static (fnptr (cc/C) [] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [] (ptr i64)))))\n(defn keep [] (-> i64) (do (primitive/store! (.cell kf) (fn [] (-> (ptr i64)) (yp))) 0))\n" + f"(defn one [] (-> i64) (let [q (primitive/call-ptr (primitive/load (.cell kf)))] {WRITE}))", "(do (keep) (+ 0 (one)))", ANEW, "(y-now)"),
    ("given by a defn* a global keeps", "(def kf (var-static (fnptr (cc/C) [] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [] (ptr i64)))))\n(defn* yd [] (-> (ptr i64)) (yp))\n(defn keep [] (-> i64) (do (primitive/store! (.cell kf) (primitive/fnptr-of yd)) 0))\n" + f"(defn one [] (-> i64) (let [q (primitive/call-ptr (primitive/load (.cell kf)))] {WRITE}))", "(do (keep) (+ 0 (one)))", ANEW, "(y-now)"),
    ("given through a pointer a library's function calls", "(import \"coil.iter\" :as iter)\n(def ff (var-static (fnptr (cc/C) [(ptr i64) i64] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [(ptr i64) i64] (ptr i64)))))\n(defn next [(a (ptr i64)) (k i64)] (-> (ptr i64)) (yp))\n(defn keep [] (-> i64) (do (primitive/store! (.cell ff) (primitive/fnptr-of next)) 0))\n" + f"(defn one [] (-> i64) (let [q (iter/fold (primitive/load (.cell ff)) (primitive/cast (ptr i64) 0) (iter/range 0 2))] {WRITE}))", "(do (keep) (+ 0 (one)))", ANEW, "(y-now)"),
    # all there is of it on a stack is what its body was put in, in a release (round 75)
    ("a defn* put in its caller", f"(defn* ask :inline (Always) [] (-> i64) (let [q (yp)] {WRITE}))\n(defn one [] (-> i64) (+ 0 (ask)))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("a defn* put in its caller, given it through a pointer", "(def kf (var-static (fnptr (cc/C) [] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [] (ptr i64)))))\n(defn keep [] (-> i64) (do (primitive/store! (.cell kf) (primitive/fnptr-of yp)) 0))\n" + f"(defn* ask :inline (Always) [] (-> i64) (let [q (primitive/call-ptr (primitive/load (.cell kf)))] {WRITE}))\n(defn one [] (-> i64) (+ 0 (ask)))", "(do (keep) (+ 0 (one)))", ANEW, "(y-now)"),
    ("a defn* put in one that is put in its caller", f"(defn* ask :inline (Always) [] (-> i64) (let [q (yp)] {WRITE}))\n(defn* mid :inline (Always) [(k i64)] (-> i64) (+ k (ask)))\n(defn one [] (-> i64) (+ 1 (mid -1)))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("a defn* put in its caller, which is given it", f"(defn* g :inline (Always) [(q (ptr i64))] (-> i64) {WRITE})\n(defn* on [(q (ptr i64))] (-> i64) (+ 0 (g q)))\n(defn one [] (-> i64) (on (yp)))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("a generic defn* that takes it itself", f"(defn* ask [T] [(v T)] (-> i64) (let [q (yp)] {WRITE}))\n(defn one [] (-> i64) (+ 0 (ask 3)))", "(+ 0 (one))", ANEW, "(y-now)"),
    ("an object of a field, read from a global", f"(deftrait Pk [Self] (pk [(s (ptr Self))] (-> i64)))\n(impl Pk i64 (pk [(q (ptr i64))] (-> i64) {WRITE}))\n(def ob (var-static (dyn Pk) (primitive/zeroed (dyn Pk))))\n(defn fill [] (-> i64) (do (primitive/store! (.cell ob) (primitive/make-dyn Pk (yp))) 0))\n(defn one [] (-> i64) (pk (primitive/load (.cell ob))))", "(do (fill) (+ 0 (one)))", ANEW, "(y-now)"),
    ("given by another type's method of that trait", "(deftrait Gt [Self] (gt [(s Self)] (-> (ptr i64))))\n(defstruct M [(k i64)])\n(defstruct N [(k i64)])\n(impl Gt M (gt [(s M)] (-> (ptr i64)) (yp)))\n(impl Gt N (gt [(s N)] (-> (ptr i64)) (.cell n)))\n(defn one [] (-> i64) (let [q (gt (N :k 1))] (do (held) (primitive/load q))))", "(+ 0 (one))", ANEW, None),
    ("given through a pointer to a function of another type", "(def kn (var-static (fnptr (cc/C) [i64] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [i64] (ptr i64)))))\n(def kf (var-static (fnptr (cc/C) [] (ptr i64)) (primitive/zeroed (fnptr (cc/C) [] (ptr i64)))))\n(defn np [(k i64)] (-> (ptr i64)) (.cell n))\n(defn keep [] (-> i64) (do (primitive/store! (.cell kf) (primitive/fnptr-of yp)) (primitive/store! (.cell kn) (primitive/fnptr-of np)) 0))\n(defn one [] (-> i64) (let [q (primitive/call-ptr (primitive/load (.cell kn)) 1)] (do (held) (primitive/load q))))", "(do (keep) (+ 0 (one)))", ANEW, None),
    ("a defn* put in its caller, that holds nothing", "(defn* ask :inline (Always) [] (-> i64) (do (held) (n-now)))\n(defn one [] (-> i64) (+ 0 (ask)))", "(+ 0 (one))", ANEW, None),
    ("a copy of one that points elsewhere", AT.replace("(yp)", "(.cell n)") + "(defn one [] (-> i64) (let [q (primitive/load (.cell at))] (do (held) (primitive/load q))))", "(do (fill) (+ 0 (one)))", ANEW, None),
    # a holder calls what the thread is in, and is on its stack for as long as that call lasts:
    # not in a release, where LLVM may make a jump of the call all the same, and the edit waits
    ("what a holder calls too, with something left to do after", "(defn g [(q (ptr i64))] (-> i64) (do (held) (primitive/load q)))\n(defn also [] (-> i64) (+ 1 (g (yp))))", "(g (.cell n))", ANEW, None),
    ("what a holder calls too, through another", "(defn g [(q (ptr i64))] (-> i64) (do (held) (primitive/load q)))\n(defn on [(q (ptr i64))] (-> i64) (+ 1 (g q)))\n(defn also [] (-> i64) (on (yp)))", "(g (.cell n))", ANEW, None),
    ("a struct that isn't in it", "(defn rdr [(r (ptr R))] (-> i64) (held))\n(defn also [] (-> i64) (do (set! (.y (.cell p)) 3) (rdr (.cell r))))", "(rdr (.cell r))", ANEW, None),
]


# what is only so where the compiler says each jump (`exact-tail-calls?`)
DEBUG_ONLY = {"what a holder calls too, with something left to do after", "what a holder calls too, through another"}
# `--release` builds each case so: LLVM then makes a jump of more calls than are in tail position
RELEASE = ["--release"] if "--release" in sys.argv[1:] else []
NAMES = [a for a in sys.argv[1:] if a != "--release"]


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-900:]!r}", flush=True)
            failures.append(what)

    for name, more, work, edit, asked in CASES:
        if NAMES and name not in NAMES:
            continue
        if RELEASE and name in DEBUG_ONLY:
            print(f"skip {name}: a release waits for it")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            at = Path(tmp).resolve()
            nap = 3000 if asked else 20000
            (at / "app.coil").write_text(APP.replace("MORE", more).replace("WORK", work).replace("NAP", str(nap)))
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:.", LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", *RELEASE, "app.coil", "-o", "app", "--emit-state", "app.state"], cwd=at, env=env,
                                   capture_output=True, text=True, timeout=900)
            check(f"{name}: it builds", build.returncode == 0, build.stdout + build.stderr)
            if build.returncode:
                continue
            program = subprocess.Popen([str(at / "app")], cwd=at, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = at / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=60)

                def value(code: str) -> str:
                    r = client.eval(code, ns="app")
                    return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

                value("(+ 1 2)")
                if asked:
                    # with no edit it is written: there is something to lose
                    value("(do (primitive/store! (.cell go) 1) 0)")
                    for _ in range(120):
                        if value(asked) == "50":
                            break
                        time.sleep(0.1)
                    check(f"{name}: with no edit, what it writes is there", value(asked) == "50", value(asked))
                    value("(do (set! (.y (.cell p)) 2) (primitive/store! (.cell n) 7) (primitive/store! (.cell seen) 0) 0)")
                value("(do (primitive/store! (.cell go) 1) 0)")
                time.sleep(0.4)
                started = time.time()
                said = value(edit)
                took = time.time() - started
                landed = "(changed P)" in said or "(redefined n)" in said
                if asked is None:
                    check(f"{name}: the edit lands while the thread is in its call", landed and took < 8, (said, took))
                else:
                    check(f"{name}: the edit waits for the thread", landed and took > 1, (said, took))
                    deadline = time.time() + 10
                    while value("(primitive/load (.cell seen))") == "0" and time.time() < deadline:
                        time.sleep(0.05)
                    seen = (value("(primitive/load (.cell seen))"), value(asked))
                    check(f"{name}: what it wrote is there", seen == ("50", "50"), seen)
                check(f"{name}: the program goes on", program.poll() is None, program.poll())
                client.close()
            finally:
                program.kill()
                program.wait()
    print(f"tail held: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
