import metac.std as std
from metac.test import Type as _Type
from metac.core import Composite, _StructRenderer, out, inout, Block
from metac.record import Record
from metac.reference import Counted


# A custom composite owning a heap allocated integer buffer. The fields are
# declared the way the stock Record declares them so the instances expose them
# as the nested values, and the method bodies are authored in the object style
# over the statement blocks: every void operation invoked on a formal parameter
# bound to the block is emitted in place
class Buffer(_StructRenderer, Composite):

  brief = "Test composite owning a heap allocated integer buffer"

  def __init__(self, name, *args, **kwargs):
    super().__init__(name, *args, dependencies=(std.stdlib_h, std.string_h, std.assert_h), **kwargs)
    self.fields = {"data": "int*", "size": "int"}

  def __setup__(self):
    super().__setup__()

    with self.method(None, "create", {"target": out(self), "size": "int"}, brief="Create the buffer holding the given number of zeroes") as m:
      def _create(m):
        b = Block(m)
        b += f"assert({m.size} >= 0);"
        m.target.size.copy(m.size)
        m.target.data = f"(int*)malloc(sizeof(int) * (size_t)({m.size}))"
        b += f"memset({m.target.data}, 0, sizeof(int) * (size_t)({m.target.size}));"
        return b
      m.code = _create

    with self.destroy as m:
      def _destroy(m):
        b = Block(m)
        b += f"free({m.target.data});"
        return b
      m.code = _destroy

    with self.copy as m:
      def _copy(m):
        b = Block(m)
        b += f"if({m.target} == {m.source}) return;"
        m.target.size.copy(m.source.size)
        m.target.data = f"(int*)malloc(sizeof(int) * (size_t)({m.source.size}))"
        b += f"memcpy({m.target.data}, {m.source.data}, sizeof(int) * (size_t)({m.source.size}));"
        return b
      m.code = _copy

    with self.move as m:
      def _move(m):
        b = Block(m)
        m.target.size.copy(m.source.size)
        m.target.data.copy(m.source.data)
        m.source.data = "NULL"
        return b
      m.code = _move

    with self.equal as m:
      def _equal(m):
        b = Block(m)
        b += f"if({m.left.size} != {m.right.size}) return 0;"
        b += f"return memcmp({m.left.data}, {m.right.data}, sizeof(int) * (size_t)({m.left.size})) == 0;"
        return b
      m.code = _equal

    with self.hash as m:
      def _hash(m):
        b = Block(m)
        index = b.local(std.size_t, "index", init=0)
        result = b.local(std.size_t, "result", init=m.target.size)
        b += f"for({index} = 0; {index} < (size_t)({m.target.size}); ++{index}) {{"
        b += f"{result} = {result} * 31 + (size_t){m.target.data}[{index}];"
        b += "}"
        b += f"return {result};"
        return b
      m.code = _hash

    with self.method("int", "get", {"target": self, "index": "int"}, brief="Get the element at the index") as m:
      def _get(m):
        b = Block(m)
        b += f"assert({m.index} >= 0 && {m.index} < {m.target.size});"
        b += f"return {m.target.data}[{m.index}];"
        return b
      m.code = _get

    with self.method(None, "set", {"target": inout(self), "index": "int", "value": "int"}, brief="Replace the element at the index") as m:
      def _set(m):
        b = Block(m)
        b += f"assert({m.index} >= 0 && {m.index} < {m.target.size});"
        b += f"{m.target.data}[{m.index}] = {m.value};"
        return b
      m.code = _set

    with self.method(None, "resize", {"target": inout(self), "size": "int"}, brief="Change the number of the elements, zeroing the added ones") as m:
      def _resize(m):
        b = Block(m)
        data = b.local("int*", "data", init=m.target.data)
        b += f"assert({m.size} >= 0);"
        m.target.data = f"(int*)malloc(sizeof(int) * (size_t)({m.size}))"
        b += f"""
          memcpy({m.target.data}, {data}, sizeof(int) * (size_t)({m.target.size} < {m.size} ? {m.target.size} : {m.size}));
          if({m.size} > {m.target.size}) {{
            memset({m.target.data} + {m.target.size}, 0, sizeof(int) * (size_t)({m.size} - {m.target.size}));
          }}
        """
        m.target.size.copy(m.size)
        b += f"free({data});"
        return b
      m.code = _resize

  def _render_struct(self, stream, header):
    super()._render_struct(stream, header)
    stream.append(f"""
      struct {self.name} {{
        int* data;
        int size;
      }};
    """)


x = _Type(type := Buffer("instance_buffer"))


# The units are authored in the object style as well: the locals declared
# through the block are bound to it, so their void operations are emitted in
# place while the value-returning ones render into the assertions by hand

b = Block()
t = b.local(type, "t")
t.create(3)
b += f"TEST_EQUAL({t.size}, 3);", f"TEST_NOT_NULL({t.data});"
t.set(1, 42)
b += f"TEST_EQUAL({t.get(1)}, 42);", f"TEST_EQUAL(*({t.data} + 1), 42);"
t.destroy()
x.unit("create()/set()/get(): the elements are stored and read back", b)

b = Block()
t = b.local(type, "t")
u = b.local(type, "u")
t.create(2)
t.set(0, 7)
u.copy(t)
b += f"TEST_TRUE({t.equal(u)});"
u.set(1, 9)
b += f"TEST_FALSE({t.equal(u)});", f"TEST_EQUAL({t.get(1)}, 0);"
u.destroy()
u.move(t)
b += f"TEST_EQUAL({u.get(0)}, 7);", f"TEST_NULL({t.data});"
u.destroy()
x.unit("copy()/move()/equal(): the copy is independent and the move leaves the source empty", b)

b = Block()
t = b.local(type, "t")
u = b.local(type, "u")
t.create(2)
u.create(2)
b += f"TEST_EQUAL({t.hash()}, {u.hash()});"
u.set(1, 1)
b += f"TEST_NOT_EQUAL({t.hash()}, {u.hash()});"
t.destroy()
u.destroy()
x.unit("hash(): the equal buffers hash alike and the different ones do not", b)

b = Block()
t = b.local(type, "t")
t.create(2)
t.set(1, 5)
t.resize(4)
b += f"TEST_EQUAL({t.size}, 4);", f"TEST_EQUAL({t.get(1)}, 5);", f"TEST_EQUAL({t.get(3)}, 0);"
t.destroy()
x.unit("resize(): the contents survive and the added elements are zeroed", b)


# The fields of the stock records nest: the assignment to a field goes through
# the generated setter, a field of a field extends the member chain
point = Record("ins_point", {"x": "int", "y": "int"})
line = Record("ins_line", {"start": point, "end": point})

z = _Type(line)

b = Block()
p = b.local(point, "p")
l = b.local(line, "l")
p.create()
l.create()
p.x = 3
p.y = 4
l.start = p
l.end.copy(l.start)
b += f"TEST_EQUAL({l.start.x}, 3);", f"TEST_EQUAL({l.end.y}, 4);"
b += f"TEST_TRUE({l.start.equal(l.end)});"
l.end.x = 5
b += f"TEST_NOT_EQUAL({l.start.x}, {l.end.x});"
b += f"TEST_EQUAL({line.get_end(l)}.x, 5);" # The reader returns the value: the member access is spelled by hand
z.unit("ins_line: the fields nest and assign through the setters", b)


# The reference handle proxies the operations of the type it references onto
# the value it references, its fields included
arc = Counted(type, name="instance_buffer_arc")

y = _Type(arc)

b = Block()
a = b.local(arc, "a")
c = b.local(arc, "c")
a.create(2)
a.set(0, 11)
c.copy(a)
b += f"TEST_EQUAL({a.size}, 2);", f"TEST_TRUE({c.equal(a)});"
a.free()
b += f"TEST_EQUAL({c.get(0)}, 11);"
c.free()
y.unit("instance_buffer_arc: the handle reaches the operations and the fields of the value referenced", b)
