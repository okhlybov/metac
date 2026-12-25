# Compile-only conformance sweep of the catalog.
#
# Unlike the two test suites (metac.test and metac.autotest) this one carries no units.
# It instantiates every container family over every element kind the C standard has to
# offer so that compiling the result - in the strict ISO C90 mode for the C90 kinds and in
# the C99 mode for the inherently C99 ones - proves that the generator emits conforming
# code for the whole catalog, not only for the few kinds the test suites happen to
# exercise. The suite found the qualifier mishandling of the pointer element kinds and the
# C99 hashing of the floating point ones exactly there, in the kinds no unit touched.
#
#   python -m metac.conformance <directory>
#
# renders <directory>/c90/<family> and <directory>/c99/<family>, a module per family; the
# caller compiles the modules the way its conformance check needs (see ci.yml).


import os

import metac.core
import metac.module
import metac.std as std

from metac.array import Array
from metac.avl_set import Set as AvlSet
from metac.bit_array import Array as BitArray
from metac.bit_vector import Vector as BitVector
from metac.btree_map import Map as BTreeMap
from metac.btree_set import Set as BTreeSet
from metac.chained_hash_map import Map as ChainedHashMap
from metac.chained_hash_set import Set as ChainedHashSet
from metac.circular_buffer import Dynamic as DynamicCircularBuffer
from metac.circular_buffer import Static as StaticCircularBuffer
from metac.counter import Counter
from metac.deque import Deque
from metac.flat_map import Map as FlatMap
from metac.flat_multimap import Map as FlatMultimap
from metac.flat_multiset import Set as FlatMultiset
from metac.flat_set import Set as FlatSet
from metac.intrusive_hash_map import Map as IntrusiveHashMap
from metac.intrusive_hash_set import Set as IntrusiveHashSet
from metac.intrusive_option import Option as IntrusiveOption
from metac.list import List
from metac.multimap import Map as Multimap
from metac.option import Option
from metac.packet import Packet
from metac.priority_queue import Queue as PriorityQueue
from metac.queue import Queue
from metac.rb_set import Set as RbSet
from metac.record import Record
from metac.reference import Counted, Raw
from metac.stack import Stack
from metac.string import String
from metac.string_buffer import Buffer
from metac.tiered_vector import Vector as TieredVector
from metac.tree_map import Map as TreeMap
from metac.treap_set import Set as TreapSet
from metac.variant import Variant
from metac.vector import Vector


metac.core.decorator = metac.core.snake_decorator


# The strictly C90 element kinds: the generated code must be strict C90 for every one of
# them, the pointer spellings and the floating types included
C90 = {
  "char": "char", "schar": "signed char", "uchar": "unsigned char",
  "short": "short", "ushort": "unsigned short",
  "int": "int", "uint": "unsigned int", "long": "long", "ulong": "unsigned long",
  "float": "float", "double": "double", "ldouble": "long double",
  "size_t": "size_t", "ptrdiff_t": "ptrdiff_t", "wchar_t": "wchar_t",
  "string": "char*", "raw_cstring": "const char*", "voidp": "void*", "cvoidp": "const void*", "intp": "int*",
  # A function pointer is an element kind in its own right - only through the functional
  # type, which the generator deliberately leaves unordered
  "callback": lambda: metac.core.Functional(None, "conformance_callback", {}),
}

# The inherently C99/C++ kinds of the catalog - the user's own choice of a C99 type
# argument: compiled as C99 they must add nothing beyond the types themselves
C99 = {
  "bool": "bool", "llong": "long long", "ullong": "unsigned long long",
  "uintptr": "uintptr_t", "intptr": "intptr_t", "intmax": "intmax_t", "uintmax": "uintmax_t",
  "int8": "int8_t", "int16": "int16_t", "int32": "int32_t", "int64": "int64_t",
  "uint8": "uint8_t", "uint16": "uint16_t", "uint32": "uint32_t", "uint64": "uint64_t",
  "ifast16": "int_fast16_t", "uleast32": "uint_least32_t",
  "float_t": "float_t", "double_t": "double_t",
  "fcomplex": "float complex", "dcomplex": "double complex", "lcomplex": "long double complex",
}

# The element-free families take one unnamed slot
NONE = {"": None}


def _sentinels(field=None):
  # The intrusive families encode the slot states as the int sentinel values - through the
  # whole element, or through the index field of a map entry
  if field:
    return {
      "empty": (lambda e: f"{e}.{field} == INT_MIN", lambda e: f"{e}.{field} = INT_MIN"),
      "deleted": (lambda e: f"{e}.{field} == INT_MAX", lambda e: f"{e}.{field} = INT_MAX"),
    }
  return {
    "empty": (lambda e: f"{e} == INT_MIN", lambda e: f"{e} = INT_MIN"),
    "deleted": (lambda e: f"{e} == INT_MAX", lambda e: f"{e} = INT_MAX"),
  }


# family -> (the element kinds it applies to, the factory taking (family, kind, element))
FAMILIES = (
  ("vector", C90, lambda p, k, e: Vector(f"{k}_{p}", e)),
  ("inlined_vector", C90, lambda p, k, e: Vector(f"{k}_{p}", e, inline_capacity=4)),
  ("packet", C90, lambda p, k, e: Packet(f"{k}_{p}", e, capacity=8)),
  ("array", C90, lambda p, k, e: Array(f"{k}_{p}", e, size=8)),
  ("tiered_vector", C90, lambda p, k, e: TieredVector(f"{k}_{p}", e)),
  ("list", C90, lambda p, k, e: List(f"{k}_{p}", e)),
  ("deque", C90, lambda p, k, e: Deque(f"{k}_{p}", e)),
  ("static_circular_buffer", C90, lambda p, k, e: StaticCircularBuffer(f"{k}_{p}", e, capacity=4)),
  ("dynamic_circular_buffer", C90, lambda p, k, e: DynamicCircularBuffer(f"{k}_{p}", e)),
  ("stack", C90, lambda p, k, e: Stack(f"{k}_{p}", e)),
  ("queue", C90, lambda p, k, e: Queue(f"{k}_{p}", e)),
  ("priority_queue", C90, lambda p, k, e: PriorityQueue(f"{k}_{p}", e)),
  ("chained_hash_set", C90, lambda p, k, e: ChainedHashSet(f"{k}_{p}", e)),
  ("intrusive_hash_set", {"int": "int"}, lambda p, k, e: IntrusiveHashSet(f"{k}_{p}", e, _sentinels(), dependencies=(std.limits_h,))),
  ("rb_set", C90, lambda p, k, e: RbSet(f"{k}_{p}", e)),
  ("avl_set", C90, lambda p, k, e: AvlSet(f"{k}_{p}", e)),
  ("treap_set", C90, lambda p, k, e: TreapSet(f"{k}_{p}", e)),
  ("flat_set", C90, lambda p, k, e: FlatSet(f"{k}_{p}", e)),
  ("flat_multiset", C90, lambda p, k, e: FlatMultiset(f"{k}_{p}", e)),
  ("btree_set", C90, lambda p, k, e: BTreeSet(f"{k}_{p}", e, order=3)),
  ("option", C90, lambda p, k, e: Option(f"{k}_{p}", e)),
  ("stated_option", C90, lambda p, k, e: Option(f"{k}_{p}", e, states=3)),
  ("intrusive_option", {"int": "int"}, lambda p, k, e: IntrusiveOption(f"{k}_{p}", e, _sentinels(), dependencies=(std.limits_h,))),
  ("chained_hash_map", C90, lambda p, k, e: ChainedHashMap(f"{k}_{p}", e, e)),
  ("intrusive_hash_map", {"int": "int"}, lambda p, k, e: IntrusiveHashMap(f"{k}_{p}", e, e, _sentinels("index"), dependencies=(std.limits_h,))),
  ("flat_map", C90, lambda p, k, e: FlatMap(f"{k}_{p}", e, e)),
  ("rb_tree_map", C90, lambda p, k, e: TreeMap(f"{k}_{p}", e, e, set=RbSet)),
  ("avl_tree_map", C90, lambda p, k, e: TreeMap(f"{k}_{p}", e, e, set=AvlSet)),
  ("treap_tree_map", C90, lambda p, k, e: TreeMap(f"{k}_{p}", e, e, set=TreapSet)),
  ("btree_map", C90, lambda p, k, e: BTreeMap(f"{k}_{p}", e, e, order=3)),
  ("flat_multimap", C90, lambda p, k, e: FlatMultimap(f"{k}_{p}", e, e)),
  ("avl_multimap", C90, lambda p, k, e: Multimap(f"{k}_{p}", e, e, set=AvlSet, collection=Vector)),
  ("chained_multimap", C90, lambda p, k, e: Multimap(f"{k}_{p}", e, e, set=ChainedHashSet, collection=List)),
  ("flat_counter", C90, lambda p, k, e: Counter(f"{k}_{p}", e, backend=FlatMap)),
  ("chained_counter", C90, lambda p, k, e: Counter(f"{k}_{p}", e, backend=ChainedHashMap)),
  ("record", C90, lambda p, k, e: Record(f"{k}_{p}", {"first": e, "second": e, "count": "int"})),
  ("variant", C90, lambda p, k, e: Variant(f"{k}_{p}", {"alternative": e, "count": "int"})),
  ("raw_reference", C90, lambda p, k, e: Raw(e, name=f"{k}_{p}")),
  ("counted_reference", C90, lambda p, k, e: Counted(e, name=f"{k}_{p}")),
  ("string", NONE, lambda p, k, e: String(f"{p}")),
  ("string_buffer", NONE, lambda p, k, e: Buffer(f"{p}")),
  ("bit_array", NONE, lambda p, k, e: BitArray(f"{p}", capacity=67)),
  ("bit_vector", NONE, lambda p, k, e: BitVector(f"{p}")),
)

# The C99-typed pass runs the parametrized families over the C99 kinds; the intrusive ones
# keep their int sentinels and the element-free ones repeat nothing
C99_FAMILIES = tuple((family, C99, factory) for family, kinds, factory in FAMILIES if kinds is C90)


def generate(directory="."):
  """Renders the sweep below the directory: <directory>/c90 and <directory>/c99, a module per family.

  Returns (the number of the instantiated types, the list of the combinations the capability
  constraints refused - the complex numbers are not orderable, so the ordered families do
  without them). Any other refusal propagates: it is a generator defect, not a conformance.
  """
  total, skipped = 0, []
  for standard, families in (("c90", FAMILIES), ("c99", C99_FAMILIES)):
    for family, kinds, factory in families:
      path = os.path.join(directory, standard, family)
      os.makedirs(path, exist_ok=True)
      with metac.module.Module(f"{standard}_{family}", directory=path, stateful=False, source_threshold=100 * 1024) as module:
        for kind, element in sorted(kinds.items()):
          try:
            module.add(factory(family, kind, element() if callable(element) else element))
            total += 1
          except metac.core.TraitError as error:
            skipped.append(f"{standard}/{family}/{kind}: {error}")
  return total, skipped
