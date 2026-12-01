// Command measure-go prints what measure.py reads of Go files: each function's counted statements, nesting,
// branches and parameters, and each file's definitions, identifier counts and line count.
//
// Usage, from this directory so no measured repository's go.mod applies: go run main.go -- FILE...
// Exit 1 on a parse error.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/format"
	"go/parser"
	"go/token"
	"os"
)

type function struct {
	File       string `json:"file"`
	Name       string `json:"name"`
	Line       int    `json:"line"`
	End        int    `json:"end"`
	Statements int    `json:"statements"`
	Nesting    int    `json:"nesting"`
	Branches   int    `json:"branches"`
	Params     int    `json:"params"`
	Signature  string `json:"signature"`
	Body       string `json:"body"`
}

type definition struct {
	Name   string `json:"name"`
	Line   int    `json:"line"`
	Method bool   `json:"method"`
}

type output struct {
	Functions   []function                `json:"functions"`
	Definitions map[string][]definition   `json:"definitions"`
	Identifiers map[string]map[string]int `json:"identifiers"`
	Lines       map[string]int            `json:"lines"`
}

func main() {
	args := os.Args[1:]
	if len(args) > 0 && args[0] == "--" {
		args = args[1:]
	}
	fset := token.NewFileSet()
	out := output{[]function{}, map[string][]definition{}, map[string]map[string]int{}, map[string]int{}}
	for _, path := range args {
		file, err := parser.ParseFile(fset, path, nil, 0)
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		functions, defs, idents := measureFile(fset, path, file)
		out.Functions = append(out.Functions, functions...)
		out.Definitions[path] = defs
		out.Identifiers[path] = idents
		out.Lines[path] = fset.File(file.Pos()).LineCount()
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(2)
	}
}

// measureFile gives the file's functions, its functions, methods and types, and the count of each identifier
// that is not the name of one of those definitions.
func measureFile(fset *token.FileSet, path string, file *ast.File) ([]function, []definition, map[string]int) {
	functions := []function{}
	defs := []definition{}
	defined := map[*ast.Ident]bool{}
	for _, decl := range file.Decls {
		switch d := decl.(type) {
		case *ast.FuncDecl:
			defined[d.Name] = true
			defs = append(defs, definition{qualname(d), fset.Position(d.Pos()).Line, d.Recv != nil})
			if d.Body != nil {
				functions = append(functions, count(fset, path, d))
			}
		case *ast.GenDecl:
			for _, spec := range d.Specs {
				if t, ok := spec.(*ast.TypeSpec); ok {
					defined[t.Name] = true
					defs = append(defs, definition{t.Name.Name, fset.Position(t.Pos()).Line, false})
				}
			}
		}
	}
	idents := map[string]int{}
	ast.Inspect(file, func(n ast.Node) bool {
		if id, ok := n.(*ast.Ident); ok && !defined[id] {
			idents[id.Name]++
		}
		return true
	})
	return functions, defs, idents
}

// qualname is Type.Method for a method, else the function's name.
func qualname(d *ast.FuncDecl) string {
	if d.Recv == nil {
		return d.Name.Name
	}
	t := d.Recv.List[0].Type
	if s, ok := t.(*ast.StarExpr); ok {
		t = s.X
	}
	switch x := t.(type) {
	case *ast.IndexExpr:
		t = x.X
	case *ast.IndexListExpr:
		t = x.X
	}
	return fmt.Sprintf("%v.%s", t, d.Name.Name)
}

// count gives a function's counts; function literals count toward it and an error return counts nothing.
func count(fset *token.FileSet, path string, d *ast.FuncDecl) function {
	statements, branches := 0, 0
	ast.Inspect(d.Body, func(n ast.Node) bool {
		if n == nil || errReturn(n) {
			return false
		}
		switch n.(type) {
		case *ast.BlockStmt, *ast.CaseClause, *ast.CommClause, *ast.EmptyStmt:
		case ast.Stmt:
			statements++
		}
		switch n.(type) {
		case *ast.IfStmt, *ast.ForStmt, *ast.RangeStmt, *ast.CaseClause, *ast.CommClause:
			branches++
		}
		return true
	})
	params := 0
	for _, field := range d.Type.Params.List {
		params += max(1, len(field.Names))
	}
	signature := *d
	signature.Doc, signature.Body = nil, nil
	return function{path, qualname(d), fset.Position(d.Pos()).Line, fset.Position(d.End()).Line,
		statements, depth(d.Body, 0), branches, params, render(fset, &signature), render(fset, d.Body)}
}

// render is the node's source as gofmt prints it.
func render(fset *token.FileSet, node ast.Node) string {
	var text bytes.Buffer
	if err := format.Node(&text, fset, node); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(2)
	}
	return text.String()
}

// errReturn reports whether n is `if err != nil` whose body is one return: neither a branch nor statements.
func errReturn(n ast.Node) bool {
	s, ok := n.(*ast.IfStmt)
	if !ok || s.Init != nil || s.Else != nil || len(s.Body.List) != 1 {
		return false
	}
	_, returns := s.Body.List[0].(*ast.ReturnStmt)
	c, ok := s.Cond.(*ast.BinaryExpr)
	return returns && ok && c.Op == token.NEQ && isIdent(c.X, "err") && isIdent(c.Y, "nil")
}

func isIdent(e ast.Expr, name string) bool {
	id, ok := e.(*ast.Ident)
	return ok && id.Name == name
}

// depth is the deepest block under n, d deep; function literals add no level, an else-if none beyond its if.
func depth(n ast.Node, d int) int {
	best := d
	ast.Inspect(n, func(c ast.Node) bool {
		if c == n {
			return true
		}
		if c == nil || errReturn(c) {
			return false
		}
		switch c.(type) {
		case *ast.IfStmt, *ast.ForStmt, *ast.RangeStmt, *ast.SwitchStmt, *ast.TypeSwitchStmt, *ast.SelectStmt:
			best = max(best, inner(c, d+1))
			return false
		}
		return true
	})
	return best
}

func inner(c ast.Node, d int) int {
	s, ok := c.(*ast.IfStmt)
	if !ok || s.Else == nil {
		return depth(c, d)
	}
	if elif, ok := s.Else.(*ast.IfStmt); ok {
		return max(depth(s.Body, d), inner(elif, d))
	}
	return max(depth(s.Body, d), depth(s.Else, d))
}
