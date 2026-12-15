
## Navigating Go and Python code

When the call has the LSP tool, use it for the Go and Python code you read
beyond what your inputs already hold, for reading as much as for editing:

- List a file's symbols before reading it, then read only the ranges you
  need.
- Find a symbol by name with workspace symbol search.
- Follow a call or a type with go to definition; hover gives its signature
  and docstring.
- Find what uses a symbol with find references or incoming calls, always
  before changing its signature, renaming it or removing it.

A search result locates a line; it is not a read. Before you cite a line a
search found, or rely on it, open the file there and read the function, class
or block around it. Take names, signatures and line numbers from the lines
you are reading, never from memory or from what another file says about them.

Use text search for what the language server does not index: strings,
comments, configuration, shell and other languages. Pyright's first answer
in a session can miss references; repeat that query once.
