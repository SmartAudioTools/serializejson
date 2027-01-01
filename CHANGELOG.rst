Unreleased
----------

* encryption: ``serializejson._encryption.work_factor(password, logn)`` sets,
  for one password and in this process, the scrypt cost written by the next
  encryptions (``2**logn``, memory ``128 * 8 * 2**logn`` bytes: 16 MiB at 14)
  instead of 18 (256 MiB, as the age tool); reading still accepts any cost from
  1 to 22, taken from the file header, so files written at 18 still open
* encryption: ``serializejson._encryption.salt(data)`` reads the scrypt salt of
  an age file without its password, and ``prime(password, salt)`` makes the
  next encryptions with ``password`` write that salt instead of a random one
  (for passwords derived from the salt, e.g. a master secret through HMAC);
  these two helpers already existed in 0.4.0 but were not documented
* fix: a document read at another scrypt cost than the one written keeps its
  salt when it is written again, so a password derived from that salt still
  opens the rewritten file
* fix: with ``encryption_key``, an error while reading the decrypted document
  is raised as is, instead of being reported as "this document is encrypted:
  pass its password as encryption_key"
* change: ``dump`` of a whole document to a path writes a temporary file in the
  same folder and renames it over the target once complete, so an error leaves
  the previous document intact. The target therefore appears under its name
  only at the end of the write, where it used to exist as soon as ``dump``
  returned: before testing that it exists, listing or deleting its folder, call
  ``serializejson.wait_writes()`` or use ``disk_write_mode="blocking"``
* fix: two dumps in a row to the same path keep the position index of the last
  one (a large first index could replace it, and was then ignored)
* fix: the position index of a document given by a relative path is stored next
  to it even if the current folder changes before the write ends, where it could
  overwrite or delete a file of the same name in the new folder
* fix: a process forked while an ``append`` is open no longer hangs at exit;
  the list stays the parent's to finish
* fix: an ``append`` abandoned because its file object was closed by the caller
  no longer writes its pending bytes to whatever file took over the descriptor
* fix: a failed encrypted ``dump`` keeps the position index of the document it
  did not replace
* fix: ``dump`` over a file owned by another user in a sticky folder (``/tmp``)
  writes it in place, where renaming is refused
* fix: an ``Encoder`` no longer keeps the last object it wrote alive
* fix: a ``"__class__"`` or ``"$ref"`` key in a ``serializejson.dotdict`` is
  escaped like in a dict, instead of being read back as an object or a
  reference. Objects of unauthorized classes loaded as dotdicts
  (``unauthorized_classes_as_dict=True, dotdict=True``) are still written back
  unchanged
* fix: ``serializejson.tools.instance`` and the plugins work when called outside
  ``dump`` and ``load``: they use the default parameters
* change: importing serializejson with a compiled module from another version
  raises an ``ImportError`` that names the file, instead of failing later
* fix: under PyQt6, loading a Qt connection that the object's ``__init__`` has
  already made no longer raises ``TypeError``
* fix: a Qt object stored in a list loads with the connections it holds, instead
  of raising "Connection: signal must be a Qt signal"
* fix: with ``dotdict=True``, a reference to an object written further in the
  document is resolved instead of being left as ``{"$ref": ...}``
* fix: ``append`` writes the position of the element in every reference: the
  second Qt object appended with its connections could not be loaded back
* fix: ``Encoder.append`` to another file completes the list of the previous
  file, which was left truncated
* fix: an exception raised while ``append`` writes an element no longer leaves
  an unreadable file: the list is closed again on the elements before it, and
  can be continued. When that is impossible (disk full, stream that cannot be
  read back), the next ``append`` of this encoder to this file raises
  ``ValueError`` until it is emptied or holds a list again
* fix: ``append`` alternating between two streams without a file descriptor
  (``BytesIO``) writes the right ``$ref`` when it comes back to the first one
* fix: calling an encoder again (``append``, ``dump``, ``close``, ``clear``)
  from the ``__reduce__`` of the element it is appending raises
  ``RuntimeError``: it mixed the elements in the file or crashed the interpreter
* fix: ``load(iterator=True)`` of a file that does not start with ``[`` gives
  every json document it holds: some were silently lost when one contained a list
* fix: ``load(iterator=True)`` left raw ``{"$ref": ...}`` dicts inside deque,
  OrderedDict, defaultdict and other dict or list subclasses
* fix: ``load(iterator=True)`` could silently give a wrong object for a
  ``$ref`` inside an element, and gave the unresolved ``$ref`` to constructors.
  A ``$ref`` to another element of the list now raises ``ValueError``.
  ``loads(dotdict=True)`` had the same wrong object with keys like ``2`` and
  ``"2"`` in one dict
* fix: a ``$ref`` to the key ``"'a'"`` gave the value of ``"a"`` when a dict had
  both keys. The format is unchanged, existing documents now load correctly
* note: ``work_factor`` and ``serializejson.jsonpath`` (json path of a loaded
  object) are reachable but not listed in ``__all__``
* fix: an instance of a class derived from ``dict`` or ``list`` lost its items
  when written (only its attributes were); they are now written under
  ``"__items__"``, as for ``OrderedDict`` and ``deque``. Documents written before
  do not contain the lost items
* fix: a ``$ref`` to a constructor argument (same object given twice to
  ``__reduce__`` arguments, nested ``defaultdict``) or into a dict with tuple
  keys raised ``TypeError`` or silently gave a wrong object. The format is
  unchanged, existing documents now load correctly
* fix: a dict with its own ``"__class__"`` key, used twice, came back as two
  different objects; an attribute of a dict subclass having the name of one of
  its keys was confused with that key by ``$ref``
* fix: ``loads(obj=...)`` silently kept the old items of a live instance of a
  ``dict`` or ``list`` subclass when the document had none; a live
  container that has items is now always replaced by a new one, and is left
  untouched if the document cannot be read
* change: ``Encoder.append`` writes the closing bracket with every element,
  over the previous one, where it used to be written by ``close()`` only: the
  file is a complete json list between two appends, even if the program is
  killed. In a file opened in append mode (``"ab"``) the bracket is
  still written by ``close()``.
  For a file object given by the caller, ``append`` now returns once the
  element is written, so that the caller can close its file at any time
* change: iterating over a file (``for element in Decoder(file)`` or
  ``load(file, iterator=True)``) whose list is truncated or malformed raises
  ``JSONDecodeError`` after the last complete element, instead of ending as if
  the file were complete. A number cut by the end of the file is no longer
  returned. A file being filled by another program can raise it too, if read
  while an element is being written
* fix: ``loads(obj=...)`` silently kept the value of the live object when the
  constructor argument in the document was ``0``, ``""``, ``False`` or ``None``;
  nested objects of the same class could be mixed up, and an object used twice
  in the document could come back as two objects. An object with a mutable
  constructor argument may now be created again instead of being kept. The
  constructor arguments of the root object itself were ignored: they are now
  applied, by calling ``__init__`` again on it if needed; its attributes that
  are not in the document are kept
* fix: ``loads(obj=..., rehydrate=False)`` failed or gave a wrong object for
  shared instances of ``dict`` or ``list`` subclasses, ``Counter`` subclasses,
  and classes with ``__getnewargs__``. Without ``updatables_classes``, the
  root object is now updated: it was returned unchanged. If it is not of the
  class of the document, a new object is returned
  An attribute that is not in the document is no longer deleted from an object
  written with constructor arguments
* fix: an instance of a ``dict`` subclass which is its own ``__dict__`` could
  not be loaded
* fix: a dict with a ``"__class__"`` key as the only constructor argument, and a
  ``$ref`` to a value under a non-string key of a dict that also has an
  ``"__init__"`` or ``"__class__"`` key, were written in a form that could not be
  loaded. Documents already written that way still cannot
* fix: ``Encoder.append`` to a file opened in append mode (``"ab"``) wrote nothing
  before ``close()``: only the closing bracket now waits for it
* fix: ``wait_writes`` also waits for the elements appended by an ``Encoder``
  that is still open
* fix: an iteration could end or fail early when a read of the file stopped
  right after the opening bracket
* change: ``loads(obj=...)`` raises ``TypeError`` when ``obj`` is not of the
  class of the document: ``obj`` was returned unchanged, without an error. With
  ``rehydrate=False`` a new object is still returned. A document whose root is
  a native type (``list``, ``dict``, ``int``, ``OrderedDict``...) still returns
  a new object, without an error, whatever the class of ``obj``
* change: the ``__setstate__`` of a class with ``__slots__`` but no
  ``__getstate__`` receives the state given by pickle, a tuple
  ``(dict or None, dict of the slots)``, instead of a single merged dict, which
  one written for pickle cannot read. A ``__setstate__`` that expected this
  merged dict must now accept the tuple. The json format does not change:
  documents already written can be loaded
* fix: two ``$ref`` to the same object outside the part loaded with
  ``load(path=...)`` gave two copies of it
* fix: a ``$ref`` inside a tuple or a ``namedtuple`` that contains itself
  through another object could be left as a raw ``{"$ref": ...}`` dict
* change: when an element cannot be loaded, an iteration over a file raises its
  error and can then be continued with the next element, where it used to end.
  A ``StopIteration`` raised by a constructor becomes a ``RuntimeError``: it
  ended the iteration silently
* fix: a ``Decoder`` whose iteration is abandoned is freed at once, with its
  thread and its file, instead of at the next garbage collection
* ``pathlib.Path`` and any ``os.PathLike`` are accepted wherever a path is
* fix: ``Encoder.append`` to a file opened for writing only (``"ab"``, ``"wb"``)
  failed after an error in an element, or on an existing list
* fix: writing to the file of an ``append`` in progress from the ``__reduce__``
  of its element raises ``RuntimeError``: the document became unreadable
* fix: ``os.fork()`` called by a ``__reduce__`` during ``append`` or ``dump``
  crashed the child process. The child now gets a ``RuntimeError`` and leaves
  the file to its parent
* fix: an object shared with the state that a ``__setstate__`` consumes, and
  written there first, is found again when the document is read: ``loads`` of
  ``[g, x]`` raised ``AttributeError`` when ``g.__setstate__`` keeps ``x``
  under another name than the one it was written under. Documents already
  written become readable, the format does not change
* fix: when a ``__setstate__`` changes a list that contains its own object and
  is still being read (``reverse``, ``clear``, ``insert``...), the finished
  object no longer replaces another element, leaving its raw envelope (a dict)
  in the list; it is added at the end of the list once complete
* fix: iterating over a file refuses the separators that ``load`` refuses
  (``[1 2]``, ``[,1]``, ``[1,,2]``, ``[1,2,]``) with a ``JSONDecodeError``, and
  accepts a leading UTF-8 byte order mark as ``load`` does
* fix: when a ``__setstate__`` modifies in place a list, a deque or a dict of
  its state (``reverse``, ``pop``, ``clear``...), the objects shared with the
  rest of the document are found again: ``loads`` gave one in place of another,
  or raised ``IndexError`` or ``KeyError``
* fix: a list written from ``self._w`` under the name ``w``, where the property
  ``w`` returns a copy, stays shared with the rest of the document when read
* fix: while iterating over a file, a ``JSONDecodeError`` raised by the
  constructor of an element (which itself reads some json) is raised for that
  element and the iteration can go on; it was reported as a malformed file, and
  the following elements were lost
* fix: an object reached through an attribute whose name contains ``.`` or
  ``[`` (set by ``setattr``, ``vars`` or a ``__getstate__``) is found again
  when the document is read, instead of raising ``AttributeError``. The format
  does not change
* fix: ``dumps`` of PyQt6 and PyQt5 values (``QPoint``, ``QSize``, ``QColor``...)
  raised ``AttributeError``
* fix: iterating over a file (``Decoder(path)``, ``load(..., iterator=True)``)
  refuses a ``}`` without its ``{`` and a backslash outside a string, as
  ``load`` does; the elements after them could be lost without an error
* fix: a ``__setstate__`` that copies a list containing its object no longer
  keeps in the copy the raw ``{"__class__": ...}`` dict of the objects still
  being read around it. While it runs, these objects are out of the list, and
  are put back at its end: a ``pop()`` on that list takes the element before,
  and such a document may now raise an error when loaded
* fix: same for a constructor (``__init__``, ``__new__``) that copies a list
  containing its object, ``loads(obj=..., rehydrate=False)`` included
* fix: an object contained in its own constructor arguments could silently lose
  the arguments that follow when loaded; it now raises a ``TypeError`` naming
  its class
* fix: a constructor or a ``__setstate__`` that copies a dict containing its
  object no longer keeps in the copy the raw ``{"__class__": ...}`` dict of the
  objects still being read around it: while it runs, they are out of that dict
* fix: a constructor that copies an argument containing the object being built
  now gets this object in its copy, instead of a raw ``{"$ref": ...}`` dict
* fix: a constructor that loads another document with the ``Decoder`` that is
  reading it no longer loses the pending references of the outer document
* fix: ``append`` indents ``bytes`` and ``bytearray`` like ``dump`` does
* fix: a dict returned by ``__getstate__`` or ``__reduce__`` and also held
  elsewhere in the document is the same dict again once loaded, when the class
  has a ``__setstate__``: it is written once, and ``{"$ref": "....__state__"}``
  points to it. Older versions cannot read such a reference; documents without
  this sharing are unchanged

Version 0.4.0
-------------
:Date: 2026-10-02

* optional authenticated encryption: ``encryption_key="password"`` on
  ``dump``/``dumps``/``dumpb``/``load``/``loads``/``Encoder``/``Decoder``
  writes and reads standard `age <https://age-encryption.org>`_ v1 files
  (scrypt passphrase, ChaCha20-Poly1305), decryptable by any age tool; any
  modified byte or wrong password raises ``DecryptionError``; ``dumps``
  returns the ASCII armored form, ``encryption_in_base64=True`` forces it
  everywhere (bytes, files) and ``False`` forces the binary form; no extra
  package: libsodium 1.0.22 is linked into the C extension (built from the
  pinned ``libsodium/`` clone), payload segments spread over all cores
* WebAssembly wheel for Pyodide (``scripts/construit_wasm.sh``): runs in the
  browser, encryption included, through the same linked libsodium
* position index: ``load(file, path="root['a'][0].b")`` reads one object of a
  json file without parsing the rest, ``serializejson.index()`` indexes a file
  already written and ``serializejson.paths()`` lists what it holds
* ``dump`` to a named file now writes that index by default, zstd compressed
  in a hidden sidecar file of the same name preceded by a dot, which leaves
  the json itself standard (``index="comment"`` appends it to the json as a
  comment line instead — one single file to move, but no other parser reads it
  any more; ``index=None`` writes none); files whose containers all stay under
  ``index_threshold`` keep no index at all
* Python 3.10 to 3.14 support (default ``object.__getstate__`` handled), numpy 2 support
* circular references and duplicates now handled for lists and dicts too (``$ref``),
  including physically shared ``__dict__`` (restored at load, beyond pickle)
* big speedups: per-class fast paths fully in C++ (encode and decode),
  SIMD parser, base64 written/read without intermediate strings,
  readable numpy arrays written straight from their buffer (``ArrayRows``)
* blosc2 compression in C without Python round trip; DETERMINISTIC internal
  multithreading via the bundled patched libblosc2 (same bytes whatever the
  thread count); parallel base64; chunked parallel fallback (``b64_blosc2p``)
* default compression switched to ``blosc2_zstd`` (old ``b64_blosc`` files
  still readable; new files need a blosc2-capable serializejson)
* homogeneous number lists written on a single line everywhere (dict values,
  nested lists), decided in C++
* fixes: segfault on 3.12/3.13 with deep/cyclic data, ``append()`` of objects,
  float subclasses written via ``repr()`` (numpy 2), docstring SyntaxWarnings
* reading rebuilds objects as the parse goes (``rehydrate=True``, the new
  default): each instance is built as soon as its envelope is read, and with
  ``obj=`` the live objects are adopted in place (identities kept, arguments
  reconciled one by one) instead of a dict tree then a second pass;
  ``rehydrate=False`` restores the previous behaviour
* Qt: signal/slot connections serialized by introspection (PySide6), whole
  widget trees with ``qt_tree=True``, QTimer/QAction state, PySide6 enums;
  ``qtpy6`` replaces ``qtpy`` (PySide6 by default); QImage rows with a stride
  not multiple of 4 bytes are no longer shifted
* ``datetime.datetime`` written as RFC 9557 text (``isoformat()``, plus
  ``[Zone/Name]`` for ``ZoneInfo``, which was not serializable before); the
  former reduce forms are still read
* ``etat_sans_defauts(obj, defaults, properties)``: C helper building the flat
  state of an object without its default values, for ``__serializejson__``
  hooks written by applications
* classes with ``__setstate__`` are decoded in C with a single
  ``__setstate__`` call (-30 % on such objects, -43 % on a deep document of
  452 objects), as are classes whose name is shortened by the application

Version 0.3.4
-------------
:Date: 2023-06-11

* Restore ducumentation


Version 0.3.3
-------------
:Date: 2022-10-18

* Big speed improvement for bytes and numpy array serialization

Version 0.3.2
-------------
:Date: 2022-10-01

* API changed
* add better support for cicular reférences and duplicates with {"$ref": ...}

Version 0.2.0
-------------
:Date: 2021-02-18

* API changed
* can serialize dict with no-string keys
* add support for cicular reférences and duplicates with {"$ref": ...}


Version 0.1.0
-------------
:Date: 2020-11-28

* change description for pipy
* add license for pipy
* enable load of tuple, time.struct_time, Counter, OrderedDict and defaultdict

Version 0.0.4
-------------
:Date: 2020-11-24
	
* API changed
* add plugins support
* add bytes, bytearray and numpy.array compression with blosc zstd
* fix itertive append and decode (not fully tested).
* fix dump of numpy types without conversion to python types(not yet numpy.float64)
