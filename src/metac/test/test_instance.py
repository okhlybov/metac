import metac.core
import metac.test # Sets the snake_case decoration for the whole suite
import metac.std as std
from metac.core import Block, Composite, Indirection, TraitError, inout, _type
from metac.record import Record
from metac.reference import Counted, Raw
from metac.list import List


def text(*lines):
  # The block text: the opening brace of the enclosing function keeps its own line
  return "\n" + "\n".join(lines) + "\n"


# A custom composite opting in to the field access by declaring the fields the
# way the stock Record does - a bare pointer field and a primitive one
class Slot(Composite):

  def __init__(self, name, *args, **kwargs):
    super().__init__(name, *args, **kwargs)
    self.fields = {"data": Indirection("int"), "count": "int"}


# Test 1: the bound operation renders what the function-style call renders
point = Record("instance_point", {"x": "int", "y": "double"})
p = point.variable("p")
q = point.variable("q")
for name, arguments in (("create", ()), ("copy", (q,)), ("move", (q,)), ("swap", (q,)), ("equal", (q,)), ("hash", ()), ("compare", (q,)), ("destroy", ())):
  operation = getattr(point, name)
  if operation.active:
    assert str(getattr(p, name)(*arguments)) == str(operation(p, *arguments)), name
  else:
    # The inactive operations keep refusing through the bound path as well
    try:
      getattr(p, name)(*arguments)
      raised = False
    except ValueError as e:
      raised = "disabled function" in str(e)
    assert raised, name
assert str(p.create()) == "instance_point_create(&p)"
assert str(p.copy(q)) == "instance_point_copy(&p, &q)"
assert str(p.move(q)) == "instance_point_move(&p, &q)"
assert str(p.swap(q)) == "_instance_point_swap(&p, &q)"
assert str(p.equal(q)) == "instance_point_equal(&p, &q)"
assert str(p.hash()) == "instance_point_hash(&p)"
assert str(p.set_x(5)) == "instance_point_set_x(&p, 5)"
assert str(p.get_x()) == "instance_point_x(&p)"
assert str(p.get_x_view()) == "instance_point_x_view(&p)"

# Test 2: the value-returning operations yield the typed expressions
assert type(p.equal(q)).__name__ == "Expression" and str(p.equal(q).type) == "int"
assert str(p.get_x_view().type) == "const int*"

# Test 3: the primitive instance realizes the protocol as the inline expressions
i = std.int.variable("i")
j = std.int.variable("j")
assert str(i.create()) == "(i) = 0"
assert str(i.copy(7)) == "(i) = (7)"
assert str(i.equal(j)) == "(i == j)"
assert str(i.compare(j)) == "(i == j ? 0 : (i < j ? -1 : +1))"
assert str(i.hash()) == "(size_t)(i)"
assert str(i.swap(j)) == str(std.int.swap(i, j))

# Test 4: a field is the nested instance spelled over the member access
assert (str(p.x), str(p.x.type), str(p.y), str(p.y.type)) == ("p.x", "int", "p.y", "double")
assert str(p.x.copy(i)) == "(p.x) = (i)"
assert str(p.x.create()) == "(p.x) = 0"
assert str(p.x.equal(i)) == "(p.x == i)"
line = Record("instance_line", {"start": point, "end": point})
l = line.variable("l")
assert (str(l.start), str(l.start.x), str(l.end), str(l.end.y)) == ("l.start", "l.start.x", "l.end", "l.end.y")
assert str(l.start.create()) == "instance_point_create(&l.start)"
assert str(l.end.copy(l.start)) == "instance_point_copy(&l.end, &l.start)"
assert str(l.end.set_x(1)) == "instance_point_set_x(&l.end, 1)"
assert str(l.start.x.hash()) == "(size_t)(l.start.x)"

# Test 5: a by-reference formal parameter exposes the operations of its base type
with line.method(None, "shift", {"target": inout(line), "dx": "int", "dy": "int"}, brief="Shift the line") as m:
  pass
target = m.target
assert target.subject_type() is line and str(target.type) == "instance_line*"
assert (str(target.start), str(target.start.x)) == ("target->start", "target->start.x")
assert str(target.create()) == "instance_line_create(target)"
assert str(target.equal(l)) == "instance_line_equal(target, &l)"
assert str(m.dx) == "dx" and m.dx.subject_type() is std.int

# Test 6: the nested types pass through, the operations not addressing the value stay unbound
lst = List("instance_list", "int")
v = lst.variable("v")
assert v.range is lst.range and v.element is lst.element
r = lst.range.variable("r")
assert r.new is lst.range.new and str(r.new(v)) == str(lst.range.new(v))

# Test 7: the unknown names are reported, the interpreter protocol probes never reach the type
for name in ("nope", "length", "dependencies", "brief"):
  try:
    getattr(p, name)
    raised = False
  except AttributeError as e:
    raised = name in str(e) and "instance_point" in str(e)
  assert raised, name
assert not hasattr(p, "__deepcopy__") and not hasattr(p, "_ipython_canary_method_should_not_exist_")

# Test 8: a reference handle binds its own operations to the handle and the pointee ones to the value referenced
arc = Counted("int", name="instance_arc")
a = arc.variable("a")
b = arc.variable("b")
assert a.subject_type() is arc and str(a.type) == "int*"
assert str(a.create()) == "a = instance_arc_new()"
assert str(a.free()) == "instance_arc_free(a)"
assert str(a.copy(b)) == "a = instance_arc_share(b)"
assert str(a.swap(b)) == "instance_arc_swap(&a, &b)"
assert str(a.equal(b)) == "((*a) == *b)"
assert str(a.hash()) == "(size_t)((*a))"
raw = Raw("int", name="instance_raw")
h = raw.variable("h")
assert h.subject_type() is raw and str(h.new()) == "instance_raw_new()"

# Test 9: the block hoists the declarations, the initialized ones declared late are assigned in place
blk = Block()
early = blk.local(std.int, "early", init=3)
assert early.name == "early" and early.block is blk
t = blk.local(point)
assert t.name == "instance_point_1"
t.create()
t.x = 7
n = blk.local(std.int, "n", init=point.get_x(t))
assert str(blk) == text(
  "  int early = 3;",
  "  instance_point instance_point_1;",
  "  int n;",
  "  instance_point_create(&instance_point_1);",
  "  instance_point_set_x(&instance_point_1, 7);",
  "  (n) = (instance_point_x(&instance_point_1));",
)

# Test 10: a void operation on a bound variable is emitted in place, a value-returning one never is
blk = Block()
t = blk.local(point)
t.create()
assert len(blk.statements) == 1
try:
  str(t.create())
  raised = False
except ValueError as e:
  raised = "already emitted" in str(e)
assert raised and len(blk.statements) == 2
try:
  f"{t.create()}"
  raised = False
except ValueError:
  raised = True
assert raised and len(blk.statements) == 3
t.equal(q)
assert len(blk.statements) == 3
u = point.variable("u") # An unbound variable renders as text exactly as before
assert str(u.create()) == "instance_point_create(&u)" and len(blk.statements) == 3

# Test 11: the field assignment goes through the setter, the plain store, or refuses
blk = Block()
l = blk.local(line, "l")
l.start = p
assert str(blk.statements[-1]) == "instance_line_set_start(&l, &p);"
slot = Slot("instance_slot")
s = blk.local(slot, "s")
s.count = 5
assert str(blk.statements[-1]) == "(s.count) = (5);"
s.data = "NULL"
assert str(blk.statements[-1]) == "(s.data) = (NULL);"
sealed = Record("instance_sealed", {"inner": point}, setters=False)
w = blk.local(sealed, "w")
try:
  w.inner = p
  raised = False
except TraitError as e:
  raised = "no setter and no plain copy" in str(e)
assert raised
try:
  p.x = 1
  raised = False
except TypeError as e:
  raised = "statement sink" in str(e)
assert raised

# Test 12: the hand-written statements are terminated and nested by their braces
blk = Block()
blk += "a = 1", "if(a) {", "b = 2;", "}", "#ifdef X", "for(;;) {", "continue;", "}", ""
assert str(blk) == text(
  "  a = 1;",
  "  if(a) {",
  "    b = 2;",
  "  }",
  "  #ifdef X",
  "  for(;;) {",
  "    continue;",
  "  }",
)
assert str(Block()) == str()

# Test 13: the local names derive from the type spelling and never repeat
blk = Block()
names = [x.name for x in (blk.local(std.int), blk.local(std.int), blk.local(std.int, "int_3"), blk.local(std.int), blk.local(_type("const char*")))]
assert names == ["int_1", "int_2", "int_3", "int_4", "cstring_1"]
blk = Block(p)
assert p.block is blk and blk.local(point).name == "instance_point_1"
blk = Block()
blk.bind(point.variable("instance_point_1"))
t = blk.local(point)
assert t.name == "instance_point_2" # The bound variable reserves its name

# Test 14: a composite local cannot be initialized in place from an rvalue once the statements began
blk = Block()
blk += "f();"
try:
  blk.local(point, init=line.get_start(l))
  raised = False
except TraitError as e:
  raised = "before the first statement" in str(e)
assert raised
src = blk.local(point, "src")
dst = blk.local(point, "dst", init=src)
assert str(blk.statements[-1]) == "instance_point_copy(&dst, &src);"

# Test 15: the block is the function body
with line.method(None, "reset", {"target": inout(line)}, brief="Reset the start of the line") as m:
  def _reset(m):
    b = Block(m)
    assert m.target.block is b and {"target"} <= b.names
    scratch = b.local(point)
    scratch.create()
    m.target.start = scratch
    return b
  m.code = _reset
assert m.definition == "void instance_line_reset(instance_line* target){" + text(
  "  instance_point instance_point_1;",
  "  instance_point_create(&instance_point_1);",
  "  instance_line_set_start(target, &instance_point_1);",
  "}",
)

# Test 16: the indirection keeps the type it is built over through the collapse
handle = Indirection(arc)
assert handle.origin is arc and handle.type is std.int and handle.indirection == 2
nested = Indirection(handle)
assert nested.origin is handle and nested.indirection == 3

# Test 17: the field setter lookup follows the house set_<field> spelling
assert point.field_setter("x") is point.set_x and point.field_setter("nope") is None

# Test 18: a field sharing the spelling with an own attribute of the variable neither derails the construction nor the assignment to it
named = Record("instance_named", {"name": "const char*", "value": "int"})
v = named.variable("v")
assert v.name == "v" and str(v.type) == "instance_named"
blk = Block()
w = blk.local(named, "w")
assert w.name == "w" and w.block is blk
w.value = 1
assert str(blk.statements[-1]) == "instance_named_set_value(&w, 1);" # The record routes the assignment through its setter
