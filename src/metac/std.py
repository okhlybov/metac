import re
import metac.core
from metac.core import Macro, _type_rxcache
from metac.module import Code, SystemHeader


math_h = SystemHeader("math.h")
tgmath_h = SystemHeader("tgmath.h")
limits_h = SystemHeader("limits.h")
float_h = SystemHeader("float.h")
assert_h = SystemHeader("assert.h")
stdio_h = SystemHeader("stdio.h")
stddef_h = SystemHeader("stddef.h")
string_h = SystemHeader("string.h")
stdbool_h = SystemHeader("stdbool.h")
complex_h = SystemHeader("complex.h")
inttypes_h = SystemHeader("inttypes.h")
stdint_h = SystemHeader("stdint.h")
stdarg_h = SystemHeader("stdarg.h")


stdlib_h = Code(interface="""
  #ifndef __STDC_WANT_LIB_EXT1__
    #define __STDC_WANT_LIB_EXT1__ 1
  #endif
  #if (defined(_MSC_VER) || defined(METAC_MSVC)) && !defined(_CRT_RAND_S)
    #define _CRT_RAND_S
  #endif
  #include <stdlib.h>
""", dependencies=(metac.core._linkage_code,))


def _primitive(name, matcher=None, cls=metac.core.Primitive, **kwargs):
  obj = cls(name, **kwargs)
  if matcher is None:
    matcher = f"^{name}$"
  _type_rxcache.append((re.compile(matcher), obj))
  return obj


bool = _primitive("_Bool", matcher=r"^(bool|_Bool)$", dependencies=(stdbool_h,))

char = _primitive("char")
signed_char = _primitive("signed char", matcher=r"^signed\s+char$")
unsigned_char = _primitive("unsigned char", matcher=r"^unsigned\s+char$")

wchar_t = _primitive("wchar_t", dependencies=(stddef_h,))

short = signed_short = short_int = signed_short_int = _primitive("short", matcher=r"^(signed\s+)?short(\s+int)?$")
unsigned_short = unsigned_short_int = _primitive("unsigned short", matcher=r"^unsigned\s+short(\s+int)?$")

int = signed = signed_int = _primitive("int", matcher=r"^(int|signed|signed\s+int)$")
unsigned = unsigned_int = _primitive("unsigned int", matcher=r"^(unsigned|unsigned\s+int)$")

long = signed_long = long_int = signed_long_int = _primitive("long", matcher=r"^(signed\s+)?long(\s+int)?$")
unsigned_long = unsigned_long_int = _primitive("unsigned long", matcher=r"^unsigned\s+long(\s+int)?$")

long_long = signed_long_long = long_long_int = signed_long_long_int = _primitive("long long", matcher=r"^(signed\s+)?long\s+long(\s+int)?$")
unsigned_long_long = unsigned_long_long_int = _primitive("unsigned long long", matcher=r"^unsigned\s+long\s+long(\s+int)?$")

size_t = _primitive("size_t", dependencies=(stddef_h,))
ptrdiff_t = _primitive("ptrdiff_t", dependencies=(stddef_h,))
uintptr_t = _primitive("uintptr_t", dependencies=(stdint_h,))
va_list = _primitive("va_list", dependencies=(stdarg_h,))


# The integer avalanche mixer - the finalizer of the composed hashes (the floating point
# ones below) on equal terms with the treap priorities and the hasher seeds of metac.random
_hash_code = Code(dependencies=(metac.core._linkage_code, size_t), interface="""
  /** @private */
  METAC_STATIC_INLINE
  size_t _metac_hash(size_t key) {
    /*
      Thomas Wang's mixing
      http://web.archive.org/web/20071223173210/http://www.concentric.net/~Ttwang/tech/inthash.htm
    */
    if(sizeof(size_t) >= 8) {
      key = (~key) + (key << 21);
      key = key ^ (key >> 24);
      key = (key + (key << 3)) + (key << 8);
      key = key ^ (key >> 14);
      key = (key + (key << 2)) + (key << 4);
      key = key ^ (key >> 28);
      key = key + (key << 31);
    } else {
      key = (key ^ 61) ^ (key >> 16);
      key = key + (key << 3);
      key = key ^ (key >> 4);
      key = key * 0x27d4eb2d;
      key = key ^ (key >> 15);
    }
    return key;
  }
""")


# SIZE_MAX is a C99 arrival (along with its <stdint.h>) - the C90 code spells the same
# constant through the width-agnostic complement, valid for every size_t out there
_size_max_code = Code(dependencies=(size_t,), interface="""
  /** @private */
  #ifndef METAC_SIZE_MAX
    #define METAC_SIZE_MAX (~(size_t)0)
  #endif
""")


# Strict C90 throughout: no <stdint.h> types, no long long constants, no frexpl()/ldexpl()
# (all C99) - so the floating point values are hashed through their decomposition into the
# sign, the exponent and the mantissa digits rather than through the representation bits.
# The decomposition is a pure function of the value, hence consistent with the equality on
# every format including the ones without canonical bit patterns, and the mantissa digits
# are folded 16 bits at a time - always fitting an unsigned long, whatever its width.
_float_code = Code(
  dependencies=(stddef_h, math_h, float_h, metac.core._linkage_code, _hash_code),
  interface="""
    /** @private */
    METAC_STATIC_INLINE
    int _metac_double_equal(double left, double right) {
      return (left == right) || ((left != left) && (right != right));
    }

    /** @private */
    METAC_STATIC_INLINE
    int _metac_double_compare(double left, double right) {
      if(left != left) return (right != right) ? 0 : +1;
      if(right != right) return -1;
      return (left > right) - (left < right);
    }

    /** @private */
    METAC_STATIC_INLINE
    size_t _metac_float_fold(size_t hash, unsigned long digits) {
      return (hash ^ (size_t)digits) * (size_t)0x01000193UL;
    }

    /** @private */
    METAC_STATIC_INLINE
    size_t _metac_double_hash(double value) {
      int exp = 0, i;
      double x;
      unsigned long digits;
      size_t h;
      if(value == 0.0) return 0; /* both zeros are equal */
      if(value != value) return (size_t)0x7fc00000UL; /* all NaNs are equal */
      if(value - value != 0.0) { /* the infinities: they equal themselves only */
        return value > 0.0 ? (size_t)0x7ff00000UL : (size_t)0xfff00000UL;
      }
      x = frexp(value, &exp); /* |value| == x * 2^exp with |x| in [0.5, 1) */
      h = x < 0.0 ? (size_t)0x632bea5bUL : 0; /* the sign */
      if(x < 0.0) x = -x;
      h += (size_t)exp * (size_t)0x9e3779b1UL; /* Knuth's multiplicative hashing of the exponent */
      x += x; /* [1, 2) */
      x -= 1.0; /* [0, 1) - the mantissa digits behind the implicit leading one */
      for(i = 0; i < (DBL_MANT_DIG + 15) / 16; ++i) {
        x *= 65536.0;
        digits = (unsigned long)x; /* the next 16 mantissa digits */
        x -= (double)digits;
        h = _metac_float_fold(h, digits);
      }
      return _metac_hash(h);
    }

    /** @private */
    METAC_STATIC_INLINE
    size_t _metac_float_hash(float value) {
      /* A float is exact as a double - the promotion keeps every bit and every class */
      return _metac_double_hash(value);
    }

    /** @private */
    METAC_STATIC_INLINE
    int _metac_long_double_equal(long double left, long double right) {
      return (left == right) || ((left != left) && (right != right));
    }

    /** @private */
    METAC_STATIC_INLINE
    int _metac_long_double_compare(long double left, long double right) {
      if(left != left) return (right != right) ? 0 : +1;
      if(right != right) return -1;
      return (left > right) - (left < right);
    }

    /** @private */
    METAC_STATIC_INLINE
    size_t _metac_long_double_hash(long double value) {
      int exp = 0, i;
      long double x;
      unsigned long digits;
      size_t h;
      if(value == 0.0L) return 0;
      if(value != value) return (size_t)0x7fc00000UL;
      if(value - value != 0.0L) {
        return value > 0.0L ? (size_t)0x7ff00000UL : (size_t)0xfff00000UL;
      }
      h = value < 0.0L ? (size_t)0x632bea5bUL : 0;
      x = value < 0.0L ? -value : value;
      /* C90 offers no frexpl(): the value is normalized into [1, 2) by the exact
         power-of-two scalings, coarse to fine */
      while(x >= 18446744073709551616.0L) { x /= 18446744073709551616.0L; exp += 64; }
      while(x < 5.42101086242752217003726400434970855712890625e-20L) { x *= 18446744073709551616.0L; exp -= 64; }
      while(x >= 256.0L) { x /= 256.0L; exp += 8; }
      while(x < 0.00390625L) { x *= 256.0L; exp -= 8; }
      while(x >= 2.0L) { x /= 2.0L; ++exp; }
      while(x < 1.0L) { x *= 2.0L; --exp; }
      h += (size_t)exp * (size_t)0x9e3779b1UL;
      x -= 1.0L;
      for(i = 0; i < (LDBL_MANT_DIG + 15) / 16; ++i) {
        x *= 65536.0L;
        digits = (unsigned long)x;
        x -= (long double)digits;
        h = _metac_float_fold(h, digits);
      }
      return _metac_hash(h);
    }
  """
)


# Floating-point primitive with total ordering (NaN sorts last, NaN == NaN, -0.0 == +0.0)
# and canonical bit/mantissa hashing consistent with equality.
class _Float(metac.core.Primitive):

  def __init__(self, *args, equal_fn="_metac_double_equal", compare_fn="_metac_double_compare", hash_fn="_metac_double_hash", dependencies=(), **kwargs):
    self._equal_fn = equal_fn
    self._compare_fn = compare_fn
    self._hash_fn = hash_fn
    super().__init__(*args, dependencies=(*dependencies, _float_code), **kwargs)

  def __setup__(self):
    super().__setup__()
    self.equal = Macro.of(self.equal, lambda left, right: f"{self._equal_fn}({left}, {right})")
    self.compare = Macro.of(self.compare, lambda left, right: f"{self._compare_fn}({left}, {right})")
    self.hash = Macro.of(self.hash, lambda target: f"{self._hash_fn}({target})")


float = _primitive("float", cls=_Float, hash_fn="_metac_float_hash")
double = _primitive("double", cls=_Float, hash_fn="_metac_double_hash")
long_double = _primitive("long double", cls=_Float, matcher=r"^long\s+double$", equal_fn="_metac_long_double_equal", compare_fn="_metac_long_double_compare", hash_fn="_metac_long_double_hash")

float_t = _primitive("float_t", cls=_Float, equal_fn="_metac_long_double_equal", compare_fn="_metac_long_double_compare", hash_fn="_metac_long_double_hash", dependencies=(math_h,))
double_t = _primitive("double_t", cls=_Float, equal_fn="_metac_long_double_equal", compare_fn="_metac_long_double_compare", hash_fn="_metac_long_double_hash", dependencies=(math_h,))


#
class _Complex(metac.core.Primitive):

  def __init__(self, *args, equal_fn="_metac_double_equal", hash_fn="_metac_double_hash", **kwargs):
    self._equal_fn = equal_fn
    self._hash_fn = hash_fn
    super().__init__(*args, dependencies=(_complex_code, _float_code), **kwargs)

  def __setup__(self):
    super().__setup__()
    self.equal = Macro.of(self.equal, lambda left, right: f"({self._equal_fn}(creal({left}), creal({right})) && {self._equal_fn}(cimag({left}), cimag({right})))")
    self.hash = Macro.of(self.hash, lambda target: f"_metac_complex_hash_combine({self._hash_fn}(creal({target})), {self._hash_fn}(cimag({target})))")

  @property
  def orderable(self):
    return False


intptr_t = _primitive("intptr_t", dependencies=(inttypes_h,))
intmax_t = _primitive("intmax_t", dependencies=(inttypes_h,))
uintmax_t = _primitive("uintmax_t", dependencies=(inttypes_h,))

for bits in (8, 16, 32, 64):
  for prefix in ("int", "uint", "int_fast", "uint_fast", "int_least", "uint_least"):
    globals()[t] = _primitive(t := f"{prefix}{bits}_t", dependencies=(inttypes_h,))

 
_complex_code = Code(
  dependencies=(complex_h, tgmath_h, limits_h, stddef_h, metac.core._linkage_code),
  interface="""
    #ifdef __cplusplus
      #include <complex>
      using metac_float_complex_t = std::complex<float>;
      using metac_double_complex_t = std::complex<double>;
      using metac_long_double_complex_t = std::complex<long double>;
    #else
      #if defined(METAC_MSVC) || defined(__TINYC__) || defined(__BORLANDC__) || defined(__TURBOC__) || defined(__DMC__) || defined(__SC__) || (defined(__LCC__) && !defined(__e2k__))
        #error This C compiler does not support C99 _Complex types. Compile as C++ or use a compiler with C99 complex support.
      #endif
      typedef float complex metac_float_complex_t;
      typedef double complex metac_double_complex_t;
      typedef long double complex metac_long_double_complex_t;
    #endif

    /** @private */
    METAC_STATIC_INLINE
    size_t _metac_complex_hash_combine(size_t re, size_t im) {
      return re ^ ((im << 1) | (im >> (sizeof(size_t) * CHAR_BIT - 1)));
    }
  """
)


long_double_complex = _primitive("metac_long_double_complex_t", cls=_Complex, matcher=r"^long\s+double\s+(complex|_Complex)$", equal_fn="_metac_long_double_equal", hash_fn="_metac_long_double_hash")
double_complex = _primitive("metac_double_complex_t", cls=_Complex, matcher=r"^double\s+(complex|_Complex)$", equal_fn="_metac_double_equal", hash_fn="_metac_double_hash")
float_complex = _primitive("metac_float_complex_t", cls=_Complex, matcher=r"^float\s+(complex|_Complex)$", equal_fn="_metac_double_equal", hash_fn="_metac_float_hash")