import math

import pytest

from tyll import NIL, Integer, Real, TyllSyntaxError, is_atom, is_nil, is_tuple, parse

# ============================================================================
# Helpers
# ============================================================================

def I(m, base=10, exp=0, suffix=""):
    return Integer(m, base, exp, suffix)


def R(m, base=10, exp=0, suffix=""):
    return Real(m, base, exp, suffix)


def same(a, b):
    """``a`` reads as ``b`` (the Syntax.md "reads as" pairs)."""
    assert parse(a) == parse(b)


def error(src, rule):
    with pytest.raises(TyllSyntaxError) as info:
        parse(src)
    assert info.value.rule == rule, str(info.value)
    return info.value


# ============================================================================
# Data model
# ============================================================================

def test_number_equality_includes_class_and_spelling():
    assert I(16) != I(1, 16, 1) != R(16)
    assert R(15, 10, -1) != R(150, 10, -2)
    assert I(1) == I(1)


def test_number_values():
    assert I(255, 16, 0).value == 255
    assert I(1, 2, 9).value == 512
    assert R(15, 10, -1).value == 1.5
    assert R(24, 16, -1).value == 1.5
    assert R(-1, 10, -1).value == -0.1


def test_number_values_never_compute_huge_powers():
    assert R(1, 10, 999_999_999).value == math.inf
    assert R(-1, 10, 999_999_999).value == -math.inf
    assert R(1, 10, -999_999_999).value == 0.0
    assert R(0, 10, 999_999_999).value == 0.0
    assert I(0, 10, 999_999_999).value == 0
    with pytest.raises(OverflowError):
        I(1, 10, 999_999_999).value


def test_real_value_near_float_limits():
    assert R(1, 10, 308).value == 1e308
    assert R(1, 10, 309).value == math.inf
    assert R(5, 10, -324).value == 5e-324
    # A long mantissa with a matching negative exponent is not tiny.
    assert R(10 ** 2000, 10, -2000).value == 1.0


def test_predicates():
    assert is_atom("a") and is_atom(I(1)) and is_atom(()) and is_atom([])
    assert not is_atom(("a",))
    assert is_tuple(()) and is_tuple(["a"]) and not is_tuple("ab") and not is_tuple(I(1))
    assert is_nil(()) and is_nil([]) and not is_nil("") and not is_nil(("a",))
    assert not is_nil(x for x in ())  # unsized: never consumed


# ============================================================================
# Top level
# ============================================================================

def test_empty_file_is_nil():
    assert parse("") == NIL
    assert parse("  # only a comment\n#| block |#\n") == NIL


def test_one_expression():
    assert parse("  abc  ") == "abc"
    assert parse("(a b)") == ("a", "b")


def test_two_expressions_error():
    e = error("a b", "11.1")
    assert (e.line, e.column, e.pos) == (1, 3, 2)
    error("(a)(b)", "11.1")
    error("a,", "11.1")


def test_tuple_factory():
    assert parse("(a [b, c] {d: e})", tuple_factory=lambda xs: xs) == ["a", [["b"], ["c"]], [["d", "e"]]]
    assert parse("nil", tuple_factory=list) == []
    assert parse("", tuple_factory=list) == []


def test_deep_nesting_is_iterative():
    depth = 100_000
    x = parse("(" * depth + ")" * depth)
    for _ in range(depth - 1):
        (x,) = x
    assert x == ()


# ============================================================================
# Characters and tokens
# ============================================================================

def test_separating_atoms():
    same('(print"Total:"(+ a 1)"items")', '(print "Total:" (+ a 1) "items")')
    same("(config.path ... 1.5)", '(config.path "..." 1.5)')
    same("(a, b ::)", '(a "," b ":" ":")')


def test_operators():
    same("(a<=b)", "(a <= b)")
    same("(x→y)", "(x → y)")
    same("(sign-name)", "(sign - name)")
    assert parse("(+-*/)") == ("+-*/",)


def test_punctuation_atoms_never_merge():
    assert parse("(¡¡a«)") == ("¡", "¡", "a", "«")


def test_non_ascii_word_characters():
    assert parse("(žaba €5 don't)") == ("žaba", "€5", "don't")


def test_forbidden_characters():
    error("(a\x00)", "11.9")
    error("(a b)", "11.9")
    error("(a​b)", "11.9")
    error("(a\rb)", "11.9")
    # Allowed inside strings and comments.
    assert parse('"a\x00b"') == "a\x00b"
    assert parse("(a #\x00\n)") == ("a",)


def test_crlf_newlines():
    assert parse("[a\r\nb]") == (("a",), ("b",))
    assert parse("[a # c\r\nb]") == (("a",), ("b",))


# ============================================================================
# Numbers
# ============================================================================

def test_decimal_numbers():
    assert parse("(.5 -.25 5.)") == (R(5, 10, -1), R(-25, 10, -2), I(5, suffix="."))
    assert parse("1_000_000") == I(1_000_000)
    assert parse("6.02_+23") == R(602, 10, 21)
    assert parse("1_+999999999") == I(1, 10, 999_999_999)
    assert parse("1_-2") == R(1, 10, -2)
    assert parse("1.5_+1") == R(15, 10, 0)


def test_based_numbers():
    assert parse("0b10_1100_0101") == I(0b1011000101, 2)
    assert parse("0x1.8") == R(24, 16, -1)
    assert parse("0b1_+9") == I(1, 2, 9)
    assert parse("0o17") == I(15, 8)
    assert parse("017") == I(17)
    assert parse("0xFf") == I(255, 16)


def test_bad_prefix_is_a_simple_string():
    assert parse("0xg") == "0xg"
    assert parse("0x.8") == "0x.8"
    assert parse("0b") == "0b"


def test_number_suffixes():
    assert parse("(75kg 5km 5km\\/h)") == (I(75, suffix="kg"), I(5, suffix="km"), I(5, suffix="km/h"))
    same("(5km/h)", "(5km / h)")
    assert parse("0b12") == I(1, 2, suffix="2")
    assert parse("1__0") == I(1, suffix="__0")
    assert parse("(1_+)") == (I(1, suffix="_"), "+")
    assert parse("5nil") == I(5, suffix="nil")
    assert parse("1_.5") == I(1, suffix="_.5")


def test_signed_numbers():
    same("(- 5)", '("-" 5)')
    assert parse("(-5)") == (I(-5),)
    assert parse("(1-2)") == (I(1), "-", I(2))
    assert parse("(1 -2)") == (I(1), I(-2))
    assert parse("[a,-1;+2]") == (("a",), I(-1), (I(2),))
    assert parse("(#|c|#-1)") == (I(-1),)
    assert parse("(a -0xg)") == ("a", "-", "0xg")
    assert parse("(--5)") == ("--", I(5))
    assert parse('("a"-5)') == ("a", "-", I(5))
    assert parse("((a)-5)") == (("a",), "-", I(5))


def test_escaped_word_is_never_a_number_or_nil():
    assert parse("\\-5") == "-5"
    error("\\5", "11.6")  # only \0 among digit escapes
    assert parse("\\x6eil") == "nil"
    assert parse("\\0") == "\x00"


# ============================================================================
# Strings
# ============================================================================

def test_string_forms_are_equal():
    assert parse('(John "John")') == ("John", "John")
    assert parse('"nil"') == "nil"
    assert parse('"5"') == "5"


def test_normal_strings():
    assert parse('"John said \\"Hello world!\\""') == 'John said "Hello world!"'
    assert parse('"a#b"') == "a#b"
    error('"abc', "11.3")
    error('"abc\ndef"', "11.4")
    error('"abc\\\ndef"', "11.4")


def test_escapes():
    same("(a\\+b a+b)", '("a+b" a + b)')
    assert parse('"\\n\\_\\t\\v\\r\\b\\a\\f\\e\\0"') == "\n \t\v\r\b\a\f\x1b\0"
    assert parse('"\\u00e9\\U0001F600\\(\\,\\\\"') == "é😀(,\\"
    assert parse("a\\_b") == "a b"


def test_byte_escapes_decode_as_utf8():
    assert parse('"\\xc3\\xa9x"') == "éx"
    assert parse("a\\xc3\\xa9") == "aé"
    error('"\\xc3x"', "11.6")
    error('"\\xff"', "11.6")


def test_invalid_escapes():
    for src in ['"\\q"', '"\\x4"', '"\\u12g4"', '"\\U00110000"', '"\\ "', "a\\", '"\\x_1"']:
        error(src, "11.6")


def test_raw_strings():
    src = '(remark "\n         Enjoyed the scenic route.\n         Planning to bring friends next time.\n        ")'
    assert parse(src) == ("remark", "Enjoyed the scenic route.\nPlanning to bring friends next time.")
    src = '(remark\n    "\n     Enjoyed.\n\n      Indented \\n # "x"\n    ")'
    assert parse(src) == ("remark", 'Enjoyed.\n\n Indented \\n # "x"')


def test_raw_string_details():
    q = '"'
    assert parse(f"{q}\n\tab\n{q}") == "ab"
    assert parse(f"{q}\n a\n\n{q}") == "a\n"
    assert parse(f"{q}\n a\n  \n{q}") == "a\n "
    assert parse(f"{q}\r\n a\r\n{q}") == "a"
    assert parse(f"\t{q}\n\t a\n\t{q}") == "a"
    error(f"\t{q}\n  a\n\t{q}", "11.5")
    error(f"{q}\na\n{q}", "11.5")
    error(f"{q}\n a\n", "11.3")


def test_raw_string_in_dict_with_continuation():
    src = '{\n    notes: \\\n        "\n         Generated by hand.\n         Edit as needed.\n        "\n}'
    assert parse(src) == (("notes", "Generated by hand.\nEdit as needed."),)


# ============================================================================
# Comments
# ============================================================================

def test_line_comments():
    assert parse("(define pi 3.14159) # close enough") == ("define", "pi", R(314159, 10, -5))
    same("(a # (\n b)", "(a b)")


def test_block_comments():
    same("(scores 9.8 #| removed after review |# 9.1)", "(scores 9.8 9.1)")
    same("#|\nThis file...\n#{ Nested }#\nEdit it!\n|#\n(a)", "(a)")
    same("(a #{ mixed )# b)", "(a b)")
    same("(a #« unicode »# b)", "(a b)")
    same('(a #| " \\ |# b)', "(a b)")
    same("[a #| x\n y |# b]", "[a b]")
    error("#| never closed", "11.3")
    error("#| #| one level |#", "11.3")


def test_overlapping_comment_marks():
    same("(a #||# b)", "(a b)")
    error("(a #|#)", "11.3")


# ============================================================================
# nil
# ============================================================================

def test_nil_forms():
    same('(nil () [] { } "nil")', '(() () () () "nil")')
    same("( #| c |#\n )", "()")
    assert parse("nil") == ()


# ============================================================================
# Lists
# ============================================================================

def test_lists():
    same("[1 2, 3]", "((1 2) (3))")
    same("(let [x 5, y (square x)] (print y))", "(let ((x 5) (y (square x))) (print y))")
    same("[\n    9.8, 8.5\n\n    9.1\n]", "((9.8) (8.5) (9.1))")


def test_list_empty_entries():
    same("[1,, 3]", "((1) () (3))")
    same("[1, 2,]", "((1) (2))")
    same("[\n    1\n    ,\n    3\n]", "((1) () (3))")


def test_list_unwrapping():
    same("[(a b), c d]", "((a b) (c d))")
    same("[(a), ((a))]", "((a) ((a)))")
    same("[[1 2, 3 4], [5 6, 7 8]]", "(((1 2) (3 4)) ((5 6) (7 8)))")
    same("[()]", "(())")
    same("[nil]", "((()))")
    same("[{a: 1}]", "(((a 1)))")


def test_raw_list_entries():
    same("[a b c;]", "(a b c)")
    same("[x y; z w]", "(x y (z w))")
    same("[a b;, c]", "(a b () (c))")
    same("[;]", "(())")


def test_separators_inside_lists():
    same("[a : b]", '((a ":" b))')
    same("[(a, b; c)]", '((a "," b ";" c))')


def test_line_continuation():
    src = '[\n    "I\'m" a long item: 1 two \\\n        3.0 0b1_+2 "five"\n]'
    same(src, '(("I\'m" a long item ":" 1 two 3.0 0b1_+2 "five"))')
    same("(a\\\nb)", "(a b)")
    same("[a\\\r\nb]", "[a b]")


# ============================================================================
# Dictionaries
# ============================================================================

def test_dictionaries():
    src = '{\n    name: "John Smith"\n    weight: 75kg\n    color: rgb 65 127 240\n}'
    same(src, '((name "John Smith") (weight 75kg) (color (rgb 65 127 240)))')


def test_dictionary_sides():
    src = "{\n first name: John\n middle name:\n color: (rgb 65 127 240)\n count: 5\n wrapped count: (5)\n}"
    same(src, "(((first name) John) ((middle name) ()) (color (rgb 65 127 240)) (count 5) ((wrapped count) (5)))")
    same("{:}", "((() ()))")


def test_dictionary_separators():
    same("{x: 12.5, y: 7.25,}", "((x 12.5) (y 7.25))")
    same('{time: "12:30"}', '((time "12:30"))')
    same("{a: 1, extra items;}", "((a 1) extra items)")
    same("{;}", "(())")
    same("{a: [b: c]}", '((a ((b ":" c))))')


def test_dictionary_errors():
    error("{a: 1,, b: 2}", "11.8")
    error("{,}", "11.8")
    error("{a b}", "11.7")
    e = error("{time: 12:30}", "11.7")
    assert e.column == 10
    error("{a: b;}", "11.7")


# ============================================================================
# Brackets
# ============================================================================

def test_bracket_errors():
    error("(a]", "11.2")
    error(")", "11.2")
    e = error("(a [b", "11.2")
    assert e.pos == 3
    error("{a: (b}", "11.2")
