# pyTYLL

A Python reader for [TYLL](https://github.com/LMauricius/TYLL-spec) (Tiny List-based Language).

## Installation

```sh
pip install pytyll
```

## Features

### TYLL parsing

**`pyTYLL`**'s baseline feature is parsing documents writen in TYLL. 
It is a LISP-based language and it parses into *S-Expressions*.
It also supports string and number syntax inspired by [TYGL](https://github.com/LMauricius/TYGL-spec) (Tiny *Generic* Language).

### Contextual evaluation

To help with actually using the parsed documents,
pyTYLL also has a built-in `Context` class for evaluating S-Expressions.
It has a very rudimetary support for functions, variables and contextual processing.

By itself, `Context` can't do much.
It has to manually be filled with any functions, macros, expansions and such.
However, this allows for full customization of any TYLL-derived programming or configuration language.

### A simple runtime

I'm not letting you have to manually fill in all the useful complexities.
The **simple runtime** is a LISP-2 derived set of functions and features,
meant to be plugged directly into a `Context`.
This allows you to have full support for a programming language and a scripting interface
out of the box. Just install `pyTYLL`!

The simple runtime can still be extended however you like it,
but users might be happy to have a familiar baseline.

## License

MIT. See [LICENSE](LICENSE).
