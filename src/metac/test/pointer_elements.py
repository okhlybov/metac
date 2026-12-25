from metac.test import *
from metac.vector import Vector
from metac.chained_hash_set import Set
from metac.chained_hash_map import Map
from metac.multimap import Map as Multimap
from metac.avl_set import Set as AvlSet
from metac.record import Record
from metac.test.cstring import cstring, s


# The pointer spellings are primitives of their own: stored as is, compared by address and
# exposed through the views spelled as "a pointer to a const pointer" (char* const*) - the
# type the C declarator syntax keeps apart from "a pointer to a const char" (const char**),
# which a const prefixing of the spelling would produce instead. Every unit below states
# the view type explicitly so a wrong spelling fails to compile rather than slip through.

# kind -> (the C spelling of an element, the view of one element, the type pointed to)
POINTER_KINDS = (
  ("string", "char*", "char* const*", "char"),
  ("raw_cstring", "const char*", "const char* const*", "char"),
  ("intp", "int*", "int* const*", "int"),
  ("voidp", "void*", "void* const*", "int"),
  ("cvoidp", "const void*", "const void* const*", "int"),
)


def _objects(type):
  # Two distinct objects for the units to address - the pointer kinds compare by address
  return f"{type} a[2]; {type} b = 0;"


def _keys():
  # The named string keys: compared by address where they index a pointer-keyed container,
  # so the units must not depend on the compiler pooling the identical literals
  return 'const char* pi = "pi"; const char* e = "e"; const char* tau = "tau"; const char* alpha = "alpha"; const char* beta = "beta"; const char* absent = "absent";'


for kind, spelling, view_type, pointed in POINTER_KINDS:
  x = Type(type := Vector(f"{kind}_vector", spelling))
  t = type.variable("t")

  x.setup(f"""
    {t.definition};
    {type.create(t)};
  """)
  x.cleanup(f"""
    {type.destroy(t)};
  """)

  x.unit(f"{type.push}(): the pointers are stored and found by address", f"""
    {_objects(pointed)}
    {type.push(t, "&a[0]")};
    {type.push(t, "&a[1]")};
    TEST_EQUAL( {type.size(t)}, 2 );
    TEST_EQUAL( {type.get(t, "0")}, &a[0] );
    TEST_EQUAL( {type.get(t, "1")}, &a[1] );
    TEST_TRUE( {type.contains(t, "&a[1]")} );
    TEST_FALSE( {type.contains(t, "&b")} );
    {type.set(t, "1", "&b")};
    TEST_FALSE( {type.contains(t, "&a[1]")} );
    TEST_TRUE( {type.contains(t, "&b")} );
  """)

  x.unit(f"{type.view}(): the view is a pointer to a const pointer to the pointee", f"""
    {_objects(pointed)}
    {view_type} view;
    {type.push(t, "&a[0]")};
    view = {type.view(t, "0")};
    TEST_EQUAL( (*view), &a[0] );
  """)

  if kind == "string":
    x.unit(f"{type.get}(): a string pointer element keeps its own qualification", f"""
      char a[] = "alpha";
      char* copy;
      {type.push(t, "a")};
      copy = {type.get(t, "0")};
      copy[0] = 'A';
      TEST_EQUAL_CHARS( a, "Alpha" );
    """)


x = Type(type := Set("intp_hash_set", "int*"))
t = type.variable("t")

x.setup(f"""
  {t.definition};
""")
x.cleanup(f"""
  {type.destroy(t)};
""")

x.unit(f"{type.put}(): the pointer elements hash and compare by address", f"""
  int a = 0, b = 0;
  {type.create(t)};
  TEST_TRUE( {type.put(t, "&a")} );
  TEST_FALSE( {type.put(t, "&a")} );
  TEST_TRUE( {type.put(t, "&b")} );
  TEST_EQUAL( {type.size(t)}, 2 );
  TEST_TRUE( {type.contains(t, "&b")} );
  TEST_EQUAL( *{type.find_view(t, "&a")}, &a );
""")


# The values are exactly representable in binary: the 32-bit x87 builds evaluate the C90
# mode with excess precision, where an inline literal keeps more digits than a double
# and the equality of a stored double against it would not hold
x = Type(type := Map("raw_cstring_double_hash_map", "double", "const char*"))
t = type.variable("t")
r = type.range.variable("r")

x.setup(f"""
  {t.definition};
  {type.create(t)};
""")
x.cleanup(f"""
  {type.destroy(t)};
""")

x.unit(f"{type.set}(): the map keyed by the plain string pointers", f"""
  {_keys()}
  {type.set(t, "pi", 1.5)};
  {type.set(t, "e", 2.25)};
  TEST_EQUAL( {type.size(t)}, 2 );
  TEST_TRUE( {type.indexed(t, "pi")} );
  TEST_FALSE( {type.indexed(t, "tau")} );
  TEST_EQUAL( *{type.view(t, "pi")}, 1.5 );
  TEST_EQUAL( {type.get(t, "e")}, 2.25 );
""")

x.unit("range: the index of an entry is viewed as a const string pointer", f"""
  const char* const* index;
  int seen = 0;
  {_keys()}
  {r.definition};
  {type.set(t, "pi", 1.5)};
  {type.set(t, "e", 2.25)};
  for({r} = {type.range.new(t)}; !{type.range.empty(r)}; {type.range.move_front(r)}) {{
    index = {type.range.index_front_view(r)};
    if((*index) == pi) {{ TEST_EQUAL( {type.range.front(r)}, 1.5 ); seen |= 1; }}
    else if((*index) == e) {{ TEST_EQUAL( {type.range.front(r)}, 2.25 ); seen |= 2; }}
    else {{ seen |= 4; }}
  }}
  TEST_EQUAL( seen, 3 );
""")


def _multimap(type, index_type, view_type, viewed):
  # A multimap over a string index, keyed either by the plain pointer or by the owning
  # string type - the range keeps the index of the current entry in a slot spelled by the
  # index type itself, so the slot, the entry view and the copied index must all agree.
  # viewed names the viewed index through the local called view: a plain pointer index is
  # viewed as a pointer to its slot, the string type hands out the const string itself
  v = type.variable("v")
  r = type.range.variable("r")
  release = f"{type.index.destroy('index')};" if type.index.destructible else str()

  x = Type(type)
  x.setup(f"""
    {v.definition};
    {type.create(v)};
  """)
  x.cleanup(f"""
    {type.destroy(v)};
  """)

  x.unit(f"{type.put}(): the string indices are told apart", f"""
    {_keys()}
    TEST_EQUAL( {type.put(v, "alpha", 1)}, 1 );
    TEST_EQUAL( {type.put(v, "beta", 2)}, 1 );
    TEST_EQUAL( {type.put(v, "alpha", 3)}, 1 );
    TEST_EQUAL( {type.size(v)}, 3 );
    TEST_EQUAL( {type.count(v, "alpha")}, 2 );
    TEST_EQUAL( {type.count(v, "beta")}, 1 );
    TEST_EQUAL( {type.get(v, "alpha")}, 1 );
    TEST_EQUAL( {type.get(v, "beta")}, 2 );
    TEST_FALSE( {type.indexed(v, "absent")} );
  """)

  x.unit("range: the front index, its view and the copied front index agree", f"""
    {index_type} index;
    {view_type} view;
    int seen = 0;
    {_keys()}
    {r.definition};
    TEST_EQUAL( {type.put(v, "alpha", 1)}, 1 );
    TEST_EQUAL( {type.put(v, "beta", 2)}, 1 );
    for({r} = {type.range.new(v)}; !{type.range.empty(r)}; {type.range.move_front(r)}) {{
      index = {type.range.index_front(r)};
      view = {type.range.index_front_view(r)};
      TEST_TRUE( strcmp(index, {viewed}) == 0 );
      if(strcmp(index, alpha) == 0) {{ seen |= 1; TEST_EQUAL( {type.range.front(r)}, 1 ); }}
      else if(strcmp(index, beta) == 0) {{ seen |= 2; TEST_EQUAL( {type.range.front(r)}, 2 ); }}
      else {{ seen |= 4; }}
      {release}
    }}
    TEST_EQUAL( seen, 3 );
  """)


_multimap(Multimap("raw_cstring_multimap", "int", "const char*", AvlSet, Vector), "const char*", "const char* const*", "(*view)")
_multimap(Multimap("cstring_multimap", "int", cstring, AvlSet, Vector), "char*", "const char*", "view")


x = Type(type := Record("pointer_record", {"name": "const char*", "link": "char*", "data": "int*"}))
t = type.variable("t")

# A record of the bare pointers owns nothing so it carries no destroy
assert not type.destructible
x.setup(f"""
  {t.definition};
  {type.create(t)};
""")
x.cleanup(str())

x.unit("views: the pointer fields are viewed as pointers to const pointers", f"""
  int a = 7;
  char buffer[16];
  {type.set_name(t, s("alpha"))};
  {type.set_link(t, "buffer")};
  {type.set_data(t, "&a")};
  {{
    const char* const* name = {getattr(type, "get_name_view")(t)};
    char* const* link = {getattr(type, "get_link_view")(t)};
    int* const* data = {getattr(type, "get_data_view")(t)};
    TEST_EQUAL_CHARS( (*name), "alpha" );
    TEST_EQUAL( (*link), buffer );
    TEST_EQUAL( (*data), &a );
  }}
  TEST_EQUAL( {type.get_data(t)}, &a );
""")
