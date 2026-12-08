// Command measure-go prints what measure.py reads of Go files: each function's counted statements, nesting,
// branches, parameters and returns, and each file's definitions, identifier counts, line count, residue items and
// package-level body: the statements, nesting and branches of its declarations' function literals.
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
	"slices"
	"strings"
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
	Returns    int    `json:"returns"`
	Signature  string `json:"signature"`
	Body       string `json:"body"`
}

type body struct {
	Line       int `json:"line"`
	Statements int `json:"statements"`
	Nesting    int `json:"nesting"`
	Branches   int `json:"branches"`
}

type definition struct {
	Name   string `json:"name"`
	Line   int    `json:"line"`
	Method bool   `json:"method"`
}

type item struct {
	Rule   string `json:"rule"`
	Name   string `json:"name"`
	Detail string `json:"detail"`
	Line   int    `json:"line"`
}

type output struct {
	Functions   []function                 `json:"functions"`
	Definitions map[string][]definition    `json:"definitions"`
	Identifiers map[string]map[string]int  `json:"identifiers"`
	Lines       map[string]int             `json:"lines"`
	Residue     map[string][]item          `json:"residue"`
	Bodies      map[string]map[string]body `json:"bodies"`
}

func main() {
	args := os.Args[1:]
	if len(args) > 0 && args[0] == "--" {
		args = args[1:]
	}
	fset := token.NewFileSet()
	out := output{[]function{}, map[string][]definition{}, map[string]map[string]int{}, map[string]int{},
		map[string][]item{}, map[string]map[string]body{}}
	for _, path := range args {
		file, src, err := parse(fset, path)
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		functions := measureFunctions(fset, path, file)
		out.Functions = append(out.Functions, functions...)
		out.Definitions[path], out.Identifiers[path] = measureFile(fset, file)
		out.Lines[path] = fset.File(file.Pos()).LineCount()
		out.Residue[path] = append(commentedCode(src, functions), residue(fset, file)...)
		out.Bodies[path] = map[string]body{"<package>": packageBody(file)}
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(2)
	}
}

// parse reads and parses one file.
func parse(fset *token.FileSet, path string) (*ast.File, []byte, error) {
	src, err := os.ReadFile(path)
	if err != nil {
		return nil, nil, err
	}
	file, err := parser.ParseFile(fset, path, src, 0)
	return file, src, err
}

// measureFunctions gives the counts of the file's functions and methods that have a body.
func measureFunctions(fset *token.FileSet, path string, file *ast.File) []function {
	functions := []function{}
	for _, decl := range file.Decls {
		if d, ok := decl.(*ast.FuncDecl); ok && d.Body != nil {
			functions = append(functions, count(fset, path, d))
		}
	}
	return functions
}

// measureFile gives the file's functions, methods and types, and the count of each identifier that is not the
// name of one of those definitions.
func measureFile(fset *token.FileSet, file *ast.File) ([]definition, map[string]int) {
	defs := []definition{}
	defined := map[*ast.Ident]bool{}
	for _, decl := range file.Decls {
		switch d := decl.(type) {
		case *ast.FuncDecl:
			defined[d.Name] = true
			defs = append(defs, definition{qualname(d), fset.Position(d.Pos()).Line, d.Recv != nil})
		case *ast.GenDecl:
			defs = append(defs, typeDefinitions(fset, d, defined)...)
		}
	}
	idents := map[string]int{}
	ast.Inspect(file, func(n ast.Node) bool {
		if id, ok := n.(*ast.Ident); ok && !defined[id] {
			idents[id.Name]++
		}
		return true
	})
	return defs, idents
}

// typeDefinitions gives the types a declaration defines and marks each one's name defined.
func typeDefinitions(fset *token.FileSet, d *ast.GenDecl, defined map[*ast.Ident]bool) []definition {
	defs := []definition{}
	for _, spec := range d.Specs {
		if t, ok := spec.(*ast.TypeSpec); ok {
			defined[t.Name] = true
			defs = append(defs, definition{t.Name.Name, fset.Position(t.Pos()).Line, false})
		}
	}
	return defs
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

// count gives a function's counts; function literals count toward it, an error return counts nothing and a
// trailing error result is not one of its returns.
func count(fset *token.FileSet, path string, d *ast.FuncDecl) function {
	statements, branches := tally(d.Body)
	results := d.Type.Results
	returns := arity(results)
	if returns > 0 && isIdent(results.List[len(results.List)-1].Type, "error") {
		returns--
	}
	signature := *d
	signature.Doc, signature.Body = nil, nil
	return function{path, qualname(d), fset.Position(d.Pos()).Line, fset.Position(d.End()).Line,
		statements, depth(d.Body, 0), branches, arity(d.Type.Params), returns, render(fset, &signature), render(fset, d.Body)}
}

// packageBody gives the counts of the file's declarations outside functions, as measure.py's `<module>` body: a
// declaration is not a statement, the statements and branches of its function literals are.
func packageBody(file *ast.File) body {
	b := body{Line: 1}
	for _, decl := range file.Decls {
		if d, ok := decl.(*ast.GenDecl); ok {
			statements, branches := tally(d)
			b.Statements += statements
			b.Branches += branches
			b.Nesting = max(b.Nesting, depth(d, 0))
		}
	}
	return b
}

// tally counts the statements and branches under n; an error return counts nothing.
func tally(n ast.Node) (int, int) {
	statements, branches := 0, 0
	ast.Inspect(n, func(n ast.Node) bool {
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
	return statements, branches
}

// arity counts a field list's entries, each name or unnamed type one; nil has none.
func arity(fields *ast.FieldList) int {
	n := 0
	if fields == nil {
		return n
	}
	for _, field := range fields.List {
		n += max(1, len(field.Names))
	}
	return n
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

// residue gives the file's statements after a return, break or continue, forwarding functions, package-level
// aliases of its functions and unused parameters of its plain functions, as measure.py's residue items.
func residue(fset *token.FileSet, file *ast.File) []item {
	items := []item{}
	funcs := map[string]bool{}
	for _, decl := range file.Decls {
		if d, ok := decl.(*ast.FuncDecl); ok && d.Recv == nil {
			funcs[d.Name.Name] = true
		}
	}
	for _, decl := range file.Decls {
		switch d := decl.(type) {
		case *ast.FuncDecl:
			if d.Body != nil {
				items = append(items, funcResidue(fset, d)...)
			}
		case *ast.GenDecl:
			items = append(items, aliases(fset, funcs, d)...)
		}
	}
	return items
}

func funcResidue(fset *token.FileSet, d *ast.FuncDecl) []item {
	name, line := qualname(d), fset.Position(d.Pos()).Line
	items := []item{}
	for _, s := range unreachable(d.Body) {
		items = append(items, item{"unreachable", name, render(fset, s), fset.Position(s.Pos()).Line})
	}
	params := names(d.Type.Params)
	used := map[string]bool{}
	ast.Inspect(d.Body, func(n ast.Node) bool {
		if id, ok := n.(*ast.Ident); ok {
			used[id.Name] = true
		}
		return true
	})
	for _, p := range params {
		if d.Recv == nil && !used[p] && !strings.HasPrefix(p, "_") {
			items = append(items, item{"unused_param", name, p, line})
		}
	}
	if forwards(d.Body, append(names(d.Recv), params...)) {
		items = append(items, item{"forwarding", name, "", line})
	}
	return items
}

// names are the field list's names; nil has none.
func names(fields *ast.FieldList) []string {
	found := []string{}
	if fields == nil {
		return found
	}
	for _, field := range fields.List {
		for _, id := range field.Names {
			found = append(found, id.Name)
		}
	}
	return found
}

// unreachable gives the first statement after a return, break or continue in each block; a labeled statement is
// a goto target.
func unreachable(body *ast.BlockStmt) []ast.Stmt {
	found := []ast.Stmt{}
	ast.Inspect(body, func(n ast.Node) bool {
		var list []ast.Stmt
		switch b := n.(type) {
		case *ast.BlockStmt:
			list = b.List
		case *ast.CaseClause:
			list = b.Body
		case *ast.CommClause:
			list = b.Body
		}
		for i := 1; i < len(list); i++ {
			if _, labeled := list[i].(*ast.LabeledStmt); exits(list[i-1]) && !labeled {
				found = append(found, list[i])
				break
			}
		}
		return true
	})
	return found
}

func exits(s ast.Stmt) bool {
	switch x := s.(type) {
	case *ast.ReturnStmt:
		return true
	case *ast.BranchStmt:
		return x.Tok == token.BREAK || x.Tok == token.CONTINUE
	}
	return false
}

// forwards reports whether the body is one call passing the parameters, and only them, as bare names.
func forwards(body *ast.BlockStmt, params []string) bool {
	if len(body.List) != 1 {
		return false
	}
	var call ast.Expr
	switch s := body.List[0].(type) {
	case *ast.ReturnStmt:
		if len(s.Results) == 1 {
			call = s.Results[0]
		}
	case *ast.ExprStmt:
		call = s.X
	}
	c, ok := call.(*ast.CallExpr)
	if !ok {
		return false
	}
	passed := []string{}
	for _, arg := range c.Args {
		id, ok := arg.(*ast.Ident)
		if !ok {
			return false
		}
		passed = append(passed, id.Name)
	}
	slices.Sort(passed)
	return slices.Equal(passed, slices.Sorted(slices.Values(params)))
}

// aliases gives each package-level `var X = f` of a plain function f of the file.
func aliases(fset *token.FileSet, funcs map[string]bool, d *ast.GenDecl) []item {
	items := []item{}
	for _, spec := range d.Specs {
		v, ok := spec.(*ast.ValueSpec)
		if !ok || d.Tok != token.VAR || len(v.Names) != 1 || len(v.Values) != 1 {
			continue
		}
		if id, ok := v.Values[0].(*ast.Ident); ok && funcs[id.Name] {
			items = append(items, item{"alias", v.Names[0].Name, "", fset.Position(v.Pos()).Line})
		}
	}
	return items
}

// commentedCode gives the first line of each run of two consecutive comment-only lines that together parse to a
// call or an assignment.
func commentedCode(src []byte, functions []function) []item {
	lines := strings.Split(string(src), "\n")
	code := map[int]bool{}
	for i := 1; i < len(lines); i++ {
		first, isFirst := strings.CutPrefix(strings.TrimSpace(lines[i-1]), "//")
		second, isSecond := strings.CutPrefix(strings.TrimSpace(lines[i]), "//")
		code[i] = isFirst && isSecond && isCode(first+"\n"+second)
	}
	items := []item{}
	for i := 1; i < len(lines); i++ {
		if code[i] && !code[i-1] {
			detail := strings.TrimSpace(lines[i-1]) + strings.TrimSpace(lines[i])
			items = append(items, item{"commented_code", enclosing(functions, i), detail, i})
		}
	}
	return items
}

func isCode(text string) bool {
	file, err := parser.ParseFile(token.NewFileSet(), "", "package p\nfunc _() {\n"+text+"\n}\n", 0)
	if err != nil {
		return false
	}
	found := false
	ast.Inspect(file, func(n ast.Node) bool {
		switch n.(type) {
		case *ast.CallExpr, *ast.AssignStmt, *ast.IncDecStmt:
			found = true
		}
		return !found
	})
	return found
}

// enclosing is the name of the function holding the line, "" outside any.
func enclosing(functions []function, line int) string {
	for _, f := range functions {
		if f.Line <= line && line <= f.End {
			return f.Name
		}
	}
	return ""
}
