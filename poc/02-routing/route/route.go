// Package main decides where an agent's shell command runs. It parses the command, never runs it.
//
// A value is a string in which \x00 stands for text known only at run time, \x01 for a glob
// and a leading \x02 for the home directory. A word can have several values (loops, braces).
package main

import (
	"fmt"
	"maps"
	"regexp"
	"slices"
	"strings"

	"mvdan.cc/sh/v3/syntax"
)

const (
	unknown = "\x00"
	glob    = "\x01"
	home    = "\x02"

	hive  = "hive"
	every = "every node" // /nod itself
	maybe = "?"
	limit = 64 // values per word
)

type state struct {
	cwd, old []string // more than one if branches disagree
	stack    [][]string
	vars     map[string][]string
	exported map[string]bool
	unsure   map[string]bool // variables that differ between branches
	funcs    map[string][]*syntax.Stmt // nil: maybe not defined
	entered  bool // went to a node by name in this command
}

func (s *state) copy() *state {
	c := *s
	c.cwd, c.old, c.stack = slices.Clone(s.cwd), slices.Clone(s.old), slices.Clone(s.stack)
	c.vars = make(map[string][]string, len(s.vars))
	for k, v := range s.vars {
		c.vars[k] = v
	}
	c.exported, c.unsure = maps.Clone(s.exported), maps.Clone(s.unsure)
	c.funcs = maps.Clone(s.funcs)
	return &c
}

func (s *state) join(o *state) {
	s.cwd, s.old = union(s.cwd, o.cwd), union(s.old, o.old)
	maps.Copy(s.unsure, o.unsure)
	maps.Copy(s.exported, o.exported)
	if !slices.EqualFunc(s.stack, o.stack, slices.Equal[[]string]) {
		s.stack = slices.Repeat([][]string{{unknown}}, 20)
	}
	for k := range o.funcs {
		if _, ok := s.funcs[k]; !ok {
			s.funcs[k] = []*syntax.Stmt{nil}
		}
	}
	for k, bodies := range s.funcs {
		other, ok := o.funcs[k]
		if !ok {
			other = []*syntax.Stmt{nil}
		}
		bodies = slices.Clone(bodies)
		for _, b := range other {
			if !slices.Contains(bodies, b) {
				bodies = append(bodies, b)
			}
		}
		s.funcs[k] = bodies
	}
	was := maps.Clone(s.vars)
	defer func() {
		for k, v := range s.vars {
			if len(v) > max(len(was[k]), len(o.vars[k])) {
				s.unsure[k] = true
			}
		}
	}()
	for k := range s.vars {
		if _, ok := o.vars[k]; !ok {
			s.vars[k] = union(s.vars[k], []string{unknown})
		}
	}
	for k, v := range o.vars {
		if w, ok := s.vars[k]; ok {
			s.vars[k] = union(w, v)
		} else {
			s.vars[k] = union(v, []string{unknown})
		}
	}
}

func union(a, b []string) []string {
	out := slices.Clone(a)
	for _, x := range b {
		if !slices.Contains(out, x) {
			out = append(out, x)
		}
	}
	if len(out) > limit {
		return []string{unknown}
	}
	return out
}

// unit is one pipeline: the places it names and the places its programs run in.
type unit struct {
	named, runs []string
	refuse      string
	program     bool // contains a program we know nothing about
	either      bool // names one of several paths, not all of them
}

func (u *unit) no(format string, a ...any) {
	if u.refuse == "" {
		u.refuse = strings.NewReplacer(unknown, "…", glob, "*", home, "~").Replace(fmt.Sprintf(format, a...))
	}
}

type router struct {
	nodes []string
	units []*unit
	depth int
	why   string
}

// Route returns a node, "hive", "split" or "refuse", and the reason for the last two.
func Route(cmd, cwd string, nodes []string) (place, why string) {
	defer func() {
		if e := recover(); e != nil {
			place, why = "refuse", fmt.Sprint("the command could not be analyzed: ", e)
		}
	}()
	r := &router{nodes: nodes}
	st := &state{cwd: []string{cwd}, old: []string{r.somewhere([]string{cwd})}, vars: map[string][]string{}, exported: map[string]bool{}, unsure: map[string]bool{}, funcs: map[string][]*syntax.Stmt{}}
	if err := r.source(cmd, st, nil); err != nil {
		return "refuse", "the command does not parse: " + err.Error()
	}
	var places []string
	for _, u := range r.units {
		p, reason := r.settle(u)
		if p == "refuse" {
			return p, reason
		}
		if p != "" {
			places = union(places, []string{p})
			r.why = reason
		}
	}
	switch len(places) {
	case 0: // only cd, echo and the like
		var at []string
		for _, c := range st.cwd {
			at = union(at, []string{r.place(c)})
		}
		if len(at) != 1 || at[0] == maybe {
			return "refuse", "it is unclear where this command ends up"
		}
		if at[0] == every {
			return hive, ""
		}
		return at[0], ""
	case 1:
		if places[0] == "split" {
			return "split", r.why
		}
		return places[0], ""
	}
	return "refuse", "parts of this command run in different places: " + strings.Join(places, ", ")
}

func (r *router) settle(u *unit) (string, string) {
	if u.refuse != "" {
		return "refuse", u.refuse
	}
	all := union(u.named, u.runs)
	switch {
	case len(all) == 0:
		return "", ""
	case slices.Contains(all, maybe):
		return "refuse", "a place is known only at run time"
	case len(u.runs) > 1:
		return "refuse", "this could run in " + strings.Join(u.runs, " or ")
	case len(all) == 1 && all[0] != every:
		return all[0], ""
	case slices.Contains(all, every) && u.program:
		return "refuse", "/nod is not a place a program can run in"
	case len(u.runs) == 1 && slices.Contains(r.nodes, u.runs[0]) && len(u.named) == 1 && slices.Contains(r.nodes, u.named[0]):
		return "refuse", fmt.Sprintf("this runs on %s but names %s", u.runs[0], u.named[0])
	}
	if u.either {
		return "refuse", "this could mean " + strings.Join(all, " or ")
	}
	return "split", "involves " + strings.Join(all, ", ")
}

// ---- paths ------------------------------------------------------------------

func (r *router) place(abs string) string {
	if strings.HasPrefix(abs, unknown) {
		return maybe
	}
	rest, ok := strings.CutPrefix(abs, "/nod")
	if !ok || (rest != "" && rest[0] != '/') {
		return hive
	}
	name, _, _ := strings.Cut(strings.TrimPrefix(rest, "/"), "/")
	switch {
	case name == "":
		return every
	case strings.Contains(name, unknown):
		return maybe
	case strings.Contains(name, glob):
		return every
	case slices.Contains(r.nodes, name):
		return name
	}
	return "!" + name
}

func (r *router) onNode(dir string) bool { return slices.Contains(r.nodes, r.place(dir)) }

// at resolves a path as seen from dir. While on a node, /x is that node's /x.
func (r *router) at(dir, p string) (abs string, err string) {
	node := r.onNode(dir)
	root := ""
	if node {
		root = "/nod/" + r.place(dir)
	}
	switch {
	case strings.HasPrefix(p, home):
		if node {
			return r.join(root+"/"+unknown, strings.TrimPrefix(p, home)), ""
		}
		dir, p = "/home/dev", strings.TrimPrefix(p, home)
		p = strings.TrimLeft(p, "/")
	case strings.HasPrefix(p, unknown):
		if node { // other nodes don't exist there
			return root + "/" + unknown, ""
		}
		return unknown, ""
	case p == "/nod" || strings.HasPrefix(p, "/nod/"):
		dir = "/"
	case strings.HasPrefix(p, "/"):
		if strings.HasPrefix(dir, unknown) { // on a node or in the hive?
			return unknown, ""
		}
		dir = root + "/"
	}
	if strings.HasPrefix(dir, unknown) {
		return unknown, ""
	}
	var parts []string
	for _, s := range strings.Split(dir+"/"+p, "/") {
		switch s {
		case "", ".":
		case "..":
			if len(parts) == 2 && parts[0] == "nod" {
				if strings.HasPrefix(p, "/") && !strings.HasPrefix(p, "/nod/") {
					continue // /.. is /
				}
				return "", "the path " + p + " leaves " + parts[1] + " with '..'"
			}
			if n := len(parts); n > 0 && !strings.Contains(parts[n-1], unknown) { // of unknown depth
				parts = parts[:n-1]
			}
		default:
			parts = append(parts, s)
		}
	}
	return "/" + strings.Join(parts, "/"), ""
}

// join adds a path below dir. It can't climb above dir, whose depth is unknown.
func (r *router) join(dir, p string) string {
	abs, _ := r.at(dir, "./"+p)
	return abs
}

func (r *router) add(list *[]string, u *unit, place string) {
	if n, ok := strings.CutPrefix(place, "!"); ok {
		u.no("/nod/%s is not a known node (nodes: %s)", n, strings.Join(r.nodes, ", "))
		return
	}
	*list = union(*list, []string{place})
}

var url = regexp.MustCompile(`^[a-z][a-z0-9+.-]*://`)

// name records that the command names a path. It reports whether it did.
func (r *router) name(vals []string, st *state, u *unit) bool {
	any := false
	for _, v := range vals {
		v = strings.TrimPrefix(v, "file://")
		if v == "" || v == "-" || strings.HasPrefix(v, "/dev/") || url.MatchString(v) {
			continue
		}
		var at []string
		for _, c := range st.cwd {
			if strings.HasPrefix(v, unknown) {
				continue // stays where the program runs
			}
			abs, err := r.at(c, v)
			if err != "" {
				u.no("%s", err)
				return true
			}
			at = union(at, []string{r.place(abs)})
			any = true
		}
		if len(at) > 1 {
			u.no("%s could be in %s", v, strings.Join(at, " or "))
		}
		for _, p := range at {
			r.add(&u.named, u, p)
		}
	}
	return any
}

func (r *router) runsHere(st *state, u *unit) {
	for _, c := range st.cwd {
		r.add(&u.runs, u, r.place(c))
	}
}

var mention = regexp.MustCompile(`(?:^|[^\w./\x00-])(/nod/[^/\s'"` + "`" + `;|&()<>:,]*)`)

func (r *router) mentions(text string, st *state, u *unit) {
	for _, m := range mention.FindAllStringSubmatch(text, -1) {
		r.name([]string{m[1]}, st, u)
	}
}

// ---- words ------------------------------------------------------------------

func product(a, b []string) []string {
	var out []string
	for _, x := range a {
		for _, y := range b {
			out = append(out, x+y)
		}
	}
	if len(out) > limit {
		return []string{unknown}
	}
	return out
}

func unescape(s string, quoted bool) string {
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c == '\\' && i+1 < len(s) && (!quoted || strings.IndexByte("$`\"\\\n", s[i+1]) >= 0) {
			i++
			if s[i] != '\n' {
				b.WriteByte(s[i])
			}
			continue
		}
		if !quoted && (c == '*' || c == '?' || c == '[') {
			b.WriteString(glob)
			continue
		}
		b.WriteByte(c)
	}
	return b.String()
}

func (r *router) word(w *syntax.Word, st *state, u *unit) []string {
	if w == nil {
		return []string{""}
	}
	syntax.SplitBraces(w)
	return r.parts(w.Parts, st, u, false)
}

func (r *router) parts(ps []syntax.WordPart, st *state, u *unit, quoted bool) []string {
	out := []string{""}
	for i, p := range ps {
		var v []string
		switch p := p.(type) {
		case *syntax.Lit:
			s := p.Value
			tilde := !quoted && i == 0 && strings.HasPrefix(s, "~")
			s = unescape(s, quoted)
			if tilde {
				_, rest, _ := strings.Cut(s, "/")
				s = home + "/" + rest
			}
			v = []string{s}
		case *syntax.SglQuoted:
			v = []string{p.Value}
		case *syntax.DblQuoted:
			v = r.parts(p.Parts, st, u, true)
		case *syntax.ParamExp:
			v = r.param(p, st, u)
		case *syntax.CmdSubst:
			v = r.subst(p.Stmts, st, u)
		case *syntax.ProcSubst:
			r.stmts(p.Stmts, st.copy(), u)
			v = []string{"/dev/fd/63"}
		case *syntax.BraceExp:
			if p.Sequence {
				v = []string{unknown}
				break
			}
			for _, e := range p.Elems {
				v = append(v, r.parts(e.Parts, st, u, false)...)
			}
		case *syntax.ExtGlob:
			v = []string{glob}
		default:
			r.inside(p, st, u)
			v = []string{unknown}
		}
		out = product(out, v)
	}
	return out
}

func (r *router) subst(ss []*syntax.Stmt, st *state, u *unit) []string {
	if len(ss) == 1 {
		if c, ok := ss[0].Cmd.(*syntax.CallExpr); ok && len(c.Args) == 1 && c.Args[0].Lit() == "pwd" {
			return st.cwd
		}
	}
	r.stmts(ss, st.copy(), u)
	return []string{unknown}
}

// inside finds commands nested in arithmetic, tests and the like.
func (r *router) inside(n syntax.Node, st *state, u *unit) {
	syntax.Walk(n, func(n syntax.Node) bool {
		if s, ok := n.(*syntax.CmdSubst); ok {
			r.stmts(s.Stmts, st.copy(), u)
			return false
		}
		return true
	})
}

func (r *router) param(p *syntax.ParamExp, st *state, u *unit) []string {
	if p.Param == nil || p.Excl || p.Length {
		return []string{unknown}
	}
	var v []string
	known := false
	switch n := p.Param.Value; n {
	case "PWD":
		v, known = st.cwd, true
	case "OLDPWD":
		v, known = st.old, true
	case "?", "#", "$", "!":
		return []string{"0"}
	default:
		v, known = st.vars[n]
		u.either = u.either || st.unsure[n]
		if !known && n == "HOME" {
			v, known = []string{home}, true
		}
	}
	if !known {
		v = []string{unknown}
	}
	switch {
	case p.Slice != nil || p.Repl != nil:
		return changed(v)
	case p.Exp != nil:
		arg := r.word(p.Exp.Word, st, u)
		switch p.Exp.Op {
		case syntax.RemSmallSuffix, syntax.RemLargeSuffix, syntax.RemSmallPrefix, syntax.RemLargePrefix:
			return trim(v, p.Exp)
		case syntax.DefaultUnset, syntax.DefaultUnsetOrNull, syntax.AssignUnset, syntax.AssignUnsetOrNull, syntax.AlternateUnset, syntax.AlternateUnsetOrNull:
			v = union(v, arg)
			u.either = true
			if !known {
				v = arg
				if len(arg) == 1 { // the variable may still be set outside
					v = union(arg, []string{unknown})
				}
			}
		case syntax.ErrorUnset, syntax.ErrorUnsetOrNull:
		default:
			return changed(v)
		}
	}
	return v
}

// changed: some edit of these values. A path under /nod may now be on any node.
func changed(vals []string) []string {
	for _, v := range vals {
		if strings.HasPrefix(v, "/nod") {
			return []string{"/nod/" + unknown}
		}
	}
	return []string{unknown}
}

// trim does ${v%pattern} and the like, for patterns of plain text and *.
func trim(vals []string, e *syntax.Expansion) []string {
	pattern := ""
	if e.Word != nil {
		pattern = e.Word.Lit()
	}
	if pattern == "" || strings.ContainsAny(pattern, `?[\`) {
		return changed(vals)
	}
	suffix := e.Op == syntax.RemSmallSuffix || e.Op == syntax.RemLargeSuffix
	expr := "(?s)^" + strings.ReplaceAll(regexp.QuoteMeta(pattern), `\*`, ".*") + "$"
	match := regexp.MustCompile(expr).MatchString
	out := make([]string, len(vals))
	for i, v := range vals {
		out[i] = v
		for n := range len(v) + 1 { // n is the length of the removed part, shortest first
			if e.Op == syntax.RemLargeSuffix || e.Op == syntax.RemLargePrefix {
				n = len(v) - n
			}
			if suffix && match(v[len(v)-n:]) {
				out[i] = v[:len(v)-n]
				break
			}
			if !suffix && match(v[:n]) {
				out[i] = v[n:]
				break
			}
		}
	}
	return out
}

// ---- statements -------------------------------------------------------------

func (r *router) source(code string, st *state, u *unit) error {
	f, err := syntax.NewParser(syntax.Variant(syntax.LangBash)).Parse(strings.NewReader(code), "")
	if err != nil {
		return err
	}
	r.stmts(f.Stmts, st, u)
	return nil
}

func (r *router) stmts(ss []*syntax.Stmt, st *state, u *unit) {
	for _, s := range ss {
		r.stmt(s, st, u, false)
	}
}

func same(a, b []string) bool { return slices.Equal(a, b) }

// stmt runs one statement. Afterwards st covers success and failure.
func (r *router) stmt(s *syntax.Stmt, st *state, u *unit, piped bool) {
	ok, failed, _ := r.chain(s, st, u, piped)
	if after := either(ok, failed); after != nil { // nil: the command always exits here
		*st = *after
	}
}

func either(a, b *state) *state {
	if a == nil {
		return b
	}
	if b != nil && a != b {
		a = a.copy()
		a.join(b)
	}
	return a
}

// chain returns the state after success and after failure (nil: can't happen). A cd is
// expected to work, so its failure is separate and counts only where || or else handles it.
func (r *router) chain(s *syntax.Stmt, st *state, u *unit, piped bool) (ok, failed, cdFailed *state) {
	if b, is := s.Cmd.(*syntax.BinaryCmd); is && (b.Op == syntax.AndStmt || b.Op == syntax.OrStmt) && len(s.Redirs) == 0 && !s.Negated {
		ok1, failed1, cd1 := r.chain(b.X, st.copy(), u, piped)
		if b.Op == syntax.AndStmt {
			if ok1 == nil {
				return nil, failed1, cd1
			}
			ok2, failed2, cd2 := r.chain(b.Y, ok1.copy(), u, piped)
			if ends(b.Y) {
				return nil, either(failed1, nil), nil
			}
			return ok2, either(failed1, failed2), cd2
		}
		if failed1 = either(failed1, cd1); failed1 == nil {
			return ok1, nil, nil
		}
		ok2, failed2, cd2 := r.chain(b.Y, failed1.copy(), u, piped)
		if ends(b.Y) {
			return ok1, nil, nil
		}
		return either(ok1, ok2), failed2, cd2
	}
	before := st.copy()
	r.simple(s, st, u, piped)
	if s.Negated {
		return st, st, nil
	}
	switch c := s.Cmd.(type) {
	case *syntax.DeclClause:
		return st, nil, nil
	case *syntax.CallExpr:
		if len(c.Args) == 0 {
			plain := true
			syntax.Walk(c, func(n syntax.Node) bool {
				if _, is := n.(*syntax.CmdSubst); is {
					plain = false
				}
				return plain
			})
			if plain {
				return st, nil, nil
			}
		}
		switch callName(s) {
		case "cd", "pushd":
			if slices.ContainsFunc(st.cwd, func(d string) bool { return strings.Contains(d, unknown) }) {
				return st, before, nil // nobody knows whether this works
			}
			return st, nil, before
		case "true", ":", "set":
			return st, nil, nil
		}
	}
	return st, st, nil
}

func (r *router) simple(s *syntax.Stmt, st *state, u *unit, piped bool) {
	if r.depth++; r.depth > 60 {
		panic("nested too deeply")
	}
	defer func() { r.depth-- }()

	if u == nil {
		u = &unit{}
		r.units = append(r.units, u)
	}
	var hdoc []string
	for _, d := range s.Redirs {
		switch d.Op {
		case syntax.Hdoc, syntax.DashHdoc:
			if d.Hdoc == nil { // empty
				continue
			}
			hdoc = append(hdoc, r.parts(d.Hdoc.Parts, st, u, true)...)
			if len(d.Word.Parts) > 0 {
				if _, plain := d.Word.Parts[0].(*syntax.Lit); !plain && len(d.Hdoc.Parts) == 1 {
					if l, ok := d.Hdoc.Parts[0].(*syntax.Lit); ok {
						hdoc = []string{l.Value}
					}
				}
			}
		case syntax.WordHdoc:
			hdoc = append(hdoc, r.word(d.Word, st, u)...)
		default:
			v := r.word(d.Word, st, u)
			if (d.Op == syntax.DplOut || d.Op == syntax.DplIn) && len(v) == 1 && strings.Trim(v[0], "0123456789-") == "" {
				continue
			}
			r.name(v, st, u)
			if slices.ContainsFunc(v, func(x string) bool { return strings.HasPrefix(x, unknown) }) {
				r.runsHere(st, u)
			}
		}
	}
	switch c := s.Cmd.(type) {
	case nil:
	case *syntax.CallExpr:
		r.call(c, st, u, piped, hdoc)
	case *syntax.BinaryCmd:
		if c.Op == syntax.AndStmt || c.Op == syntax.OrStmt {
			r.stmt(c.X, st, u, piped)
			r.stmt(c.Y, st, u, piped)
			break
		}
		r.stmt(c.X, st.copy(), u, piped)
		r.stmt(c.Y, st.copy(), u, true)
	case *syntax.Subshell:
		r.stmts(c.Stmts, st.copy(), r.inner(u, s, piped))
	case *syntax.Block:
		r.stmts(c.Stmts, st, r.inner(u, s, piped))
	case *syntax.IfClause:
		r.branch(c, st, r.inner(u, s, piped))
	case *syntax.WhileClause:
		in := r.inner(u, s, piped)
		r.loop(st, func(st *state) { r.stmts(c.Cond, st, in); r.stmts(c.Do, st, in) })
	case *syntax.ForClause:
		in := r.inner(u, s, piped)
		if it, ok := c.Loop.(*syntax.WordIter); ok {
			var vals []string
			for _, w := range it.Items {
				vals = union(vals, r.word(w, st, u))
			}
			if len(it.Items) == 0 {
				vals = []string{unknown}
			}
			st.vars[it.Name.Value] = vals
		} else {
			r.inside(c.Loop, st, u)
		}
		r.loop(st, func(st *state) { r.stmts(c.Do, st, in) })
	case *syntax.CaseClause:
		in := r.inner(u, s, piped)
		r.word(c.Word, st, u)
		after := st.copy()
		for _, i := range c.Items {
			b := st.copy()
			r.stmts(i.Stmts, b, in)
			after.join(b)
		}
		*st = *after
	case *syntax.FuncDecl:
		if c.Name != nil {
			st.funcs[c.Name.Value] = []*syntax.Stmt{c.Body}
		}
	case *syntax.DeclClause:
		r.assign(c.Args, st, u)
		if c.Variant.Value == "export" {
			for _, a := range c.Args {
				if a.Name != nil {
					st.exported[a.Name.Value] = true
				}
			}
		}
	case *syntax.TimeClause:
		if c.Stmt != nil {
			r.stmt(c.Stmt, st, u, piped)
		}
	case *syntax.CoprocClause:
		r.stmt(c.Stmt, st.copy(), u, piped)
	case *syntax.TestClause:
		r.inside(c, st, u)
		syntax.Walk(c, func(n syntax.Node) bool {
			if t, ok := n.(*syntax.UnaryTest); ok && strings.Contains("-e -f -d -r -s -w -x -L -h -S -p -b -c", t.Op.String()) {
				if w, ok := t.X.(*syntax.Word); ok {
					r.name(r.word(w, st, u), st, u)
				}
			}
			return true
		})
	default:
		r.inside(s, st, u)
	}
}

// inner: the statements of a compound are separate, unless they feed a pipe or a redirect.
func (r *router) inner(u *unit, s *syntax.Stmt, piped bool) *unit {
	if len(s.Redirs) == 0 && !piped && len(u.named)+len(u.runs) == 0 && u == r.units[len(r.units)-1] {
		return nil
	}
	return u
}

func (r *router) branch(c *syntax.IfClause, st *state, u *unit) {
	yes, no := st.copy(), st
	if n := len(c.Cond); n > 0 {
		r.stmts(c.Cond[:n-1], st, u)
		ok, failed, cdFailed := r.chain(c.Cond[n-1], st, u, false)
		if failed = either(failed, cdFailed); failed == nil {
			failed = ok
		}
		if ok == nil {
			ok = failed
		}
		yes, no = ok.copy(), failed.copy()
	}
	r.stmts(c.Then, yes, u)
	if c.Else != nil {
		r.branch(c.Else, no, u)
	}
	if n := len(c.Then); n > 0 && ends(c.Then[n-1]) {
		*st = *no
		return
	}
	*st = *either(yes, no)
}

func (r *router) loop(st *state, body func(*state)) {
	sameVars := func(a, b map[string][]string) bool { return maps.EqualFunc(a, b, slices.Equal[[]string]) }
	for range 4 {
		all := st.copy()
		once := st.copy()
		body(once)
		all.join(once)
		done := same(all.cwd, st.cwd) && same(all.old, st.old) && sameVars(all.vars, st.vars) &&
			slices.EqualFunc(all.stack, st.stack, slices.Equal[[]string])
		*st = *all
		if done {
			return
		}
	}
	once := st.copy()
	body(once)
	for k, v := range once.vars {
		if !same(v, st.vars[k]) {
			st.vars[k] = []string{unknown}
		}
	}
	// It keeps moving. It may still be certain which node it stays on.
	st.cwd, st.old = []string{r.somewhere(st.cwd)}, []string{r.somewhere(st.old)}
}

// somewhere is an unknown directory, on a node if all of these are.
func (r *router) somewhere(dirs []string) string {
	p := r.place(dirs[0])
	for _, d := range dirs {
		if !r.onNode(d) || r.place(d) != p {
			return unknown
		}
	}
	return "/nod/" + p + "/" + unknown
}

func callName(s *syntax.Stmt) string {
	if c, ok := s.Cmd.(*syntax.CallExpr); ok && len(c.Args) > 0 {
		return c.Args[0].Lit()
	}
	return ""
}

func ends(s *syntax.Stmt) bool {
	switch n := callName(s); n {
	case "exit", "return", "break", "continue":
		return true
	}
	if b, ok := s.Cmd.(*syntax.Block); ok && len(b.Stmts) > 0 {
		return ends(b.Stmts[len(b.Stmts)-1])
	}
	if b, ok := s.Cmd.(*syntax.BinaryCmd); ok && b.Op == syntax.AndStmt {
		return ends(b.Y)
	}
	return false
}

func (r *router) assign(as []*syntax.Assign, st *state, u *unit) {
	for _, a := range as {
		if a.Name == nil || a.Naked {
			continue
		}
		var v []string
		before := u.either
		u.either = false
		if a.Array != nil {
			for _, e := range a.Array.Elems {
				v = union(v, r.word(e.Value, st, u))
			}
		} else {
			v = r.word(a.Value, st, u)
		}
		if a.Append && a.Array == nil && a.Index == nil {
			if old, ok := st.vars[a.Name.Value]; ok {
				v = product(old, v)
			} else {
				v = []string{unknown}
			}
		} else if a.Append || a.Index != nil {
			v = union(st.vars[a.Name.Value], v)
		}
		st.vars[a.Name.Value] = v
		if !a.Append && a.Index == nil {
			delete(st.unsure, a.Name.Value)
		}
		if u.either {
			st.unsure[a.Name.Value] = true
		}
		u.either = u.either || before
	}
}

// ---- commands ---------------------------------------------------------------

func set(s string) map[string]bool {
	m := map[string]bool{}
	for _, x := range strings.Fields(s) {
		m[x] = true
	}
	return m
}

var (
	// No matter where they run.
	neutral = set("echo printf true false : exit return set unset export local readonly declare typeset shopt sleep wait date seq umask ulimit break continue shift basename dirname tr expr let trap")
	// Touch only the paths they are given. The value is the number of leading arguments that are not paths.
	files = map[string]int{"grep": 1, "egrep": 1, "fgrep": 1, "zgrep": 1, "rg": 1, "sed": 1, "awk": 1, "gawk": 1, "jq": 1, "chmod": 1, "chown": 1, "chgrp": 1}
	// Read standard input when given no path.
	filters = set("cat head tail sort uniq cut wc grep egrep fgrep rg sed awk gawk jq nl tac rev less more column paste fmt fold xxd od hexdump md5sum sha1sum sha256sum base64 strings iconv tee gzip gunzip zcat")
	// Single-letter options followed by an argument that is not a path.
	optArg = map[string]string{"head": "nc", "tail": "ncs", "sort": "kt", "cut": "dfbc", "awk": "Fv", "gawk": "Fv", "grep": "ABCme", "egrep": "ABCme",
		"rg": "ABCmegtTj", "sed": "el", "du": "d", "stat": "c", "xxd": "lscg", "od": "tANjw", "uniq": "fsw", "diff": "U", "column": "st", "paste": "d", "fold": "w", "tree": "LIP", "touch": "dt", "jq": "", "truncate": "s", "mkdir": "m"}
	interpreters = set("python python3 node ruby perl php deno bun")
	shells       = set("bash sh dash zsh")
)

func init() {
	for f := range set("cat ls rm cp mv ln touch mkdir rmdir stat file du df wc head tail sort uniq cut nl tac rev diff cmp comm paste md5sum sha1sum sha256sum cksum readlink realpath tree less more tee truncate shred xxd od hexdump strings gzip gunzip zcat column base64 iconv fmt fold find") {
		files[f] = 0
	}
}

func one(v []string) string {
	if len(v) == 1 {
		return v[0]
	}
	return unknown
}

func (r *router) call(c *syntax.CallExpr, st *state, u *unit, piped bool, hdoc []string) {
	if len(c.Args) == 0 {
		r.assign(c.Assigns, st, u)
		return
	}
	for _, a := range c.Assigns {
		for _, v := range r.word(a.Value, st, u) {
			r.mentions(v, st, u)
		}
	}
	var args [][]string
	for _, w := range c.Args {
		args = append(args, r.word(w, st, u))
	}
	if shells[callName(&syntax.Stmt{Cmd: c})] && len(c.Assigns) > 0 {
		st = st.copy()
		r.assign(c.Assigns, st, u)
		for _, a := range c.Assigns {
			st.exported[a.Name.Value] = true
		}
	}
	r.run(args, st, u, piped, false, hdoc)
}

// child is the state a new shell starts with: only exported variables are known.
func (s *state) child() *state {
	c := s.copy()
	c.funcs = map[string][]*syntax.Stmt{}
	for k := range c.vars {
		if !c.exported[k] {
			delete(c.vars, k)
		}
	}
	return c
}

func (r *router) run(args [][]string, st *state, u *unit, piped, fromPipe bool, hdoc []string) {
	if len(args) == 0 {
		return
	}
	full := one(args[0])
	if full == glob {
		full = "["
	}
	cmd := full[strings.LastIndexByte(full, '/')+1:]
	rest := args[1:]
	if strings.Contains(full, "/") {
		r.name(args[0], st, u)
	}
	if bodies, ok := st.funcs[full]; ok {
		if r.depth > 30 {
			panic("recursive function")
		}
		for i := 1; i < 10; i++ {
			v := []string{""}
			if i <= len(rest) {
				v = rest[i-1]
			}
			st.vars[fmt.Sprint(i)] = v
		}
		var all []string
		for _, a := range rest {
			all = union(all, a)
		}
		st.vars["@"], st.vars["*"] = all, all
		var after *state
		for _, body := range bodies {
			one := st.copy()
			if body != nil {
				r.stmt(body, one, u, piped)
			}
			after = either(after, one)
		}
		*st = *after
		return
	}
	switch cmd {
	case "cd", "pushd":
		r.cd(cmd, rest, st, u)
		return
	case "popd":
		if n := len(st.stack); n > 0 {
			st.old, st.cwd, st.stack = st.cwd, st.stack[n-1], st.stack[:n-1]
		} // else it fails and stays
		return
	case "read", "mapfile", "readarray":
		for _, a := range rest {
			st.vars[one(a)] = []string{unknown}
		}
		return
	case "hm": // our own command line lives in the hive
		u.runs = union(u.runs, []string{hive})
		return
	case "sudo", "env", "nice", "nohup", "time", "timeout", "command", "exec", "stdbuf", "builtin", "ionice", "setsid":
		i := 0
		for i < len(rest) {
			v := one(rest[i])
			if strings.HasPrefix(v, "-") {
				if cmd == "command" && (v == "-v" || v == "-V") {
					r.runsHere(st, u)
					return
				}
				if v == "-u" || v == "-n" || v == "-s" || v == "-k" || v == "-g" {
					i++
				}
				if v == "-C" || v == "-D" || v == "--chdir" {
					r.runsHere(st, u)
					u.program = true
					u.no("%s %s changes the directory; use cd instead", cmd, v)
				}
			} else if strings.Contains(v, "=") {
				r.mentions(v, st, u)
			} else if cmd == "timeout" && v != "" && v[0] >= '0' && v[0] <= '9' {
			} else {
				break
			}
			i++
		}
		if i < len(rest) {
			r.run(rest[i:], st, u, piped, fromPipe, hdoc)
		}
		return
	case "xargs":
		i := 0
		for i < len(rest) && strings.HasPrefix(one(rest[i]), "-") {
			if v := one(rest[i]); len(v) == 2 && strings.Contains("InPLdsE", v[1:]) {
				i++
			}
			i++
		}
		if i < len(rest) {
			r.run(rest[i:], st, u, true, true, nil)
		}
		return
	case "eval":
		var parts []string
		for _, a := range rest {
			parts = append(parts, one(a))
		}
		r.code(strings.Join(parts, " "), st, u)
		return
	case "[", "test":
		for i, a := range rest {
			if len(one(a)) == 2 && strings.Contains("-e -f -d -r -s -w -x -L -h", one(a)) && i+1 < len(rest) {
				r.name(rest[i+1], st, u)
			}
		}
		return
	case "find":
		r.find(rest, st, u)
		return
	}
	if shells[cmd] {
		for i, a := range rest {
			if v := one(a); strings.HasPrefix(v, "-") && !strings.HasPrefix(v, "--") && strings.HasSuffix(v, "c") && i+1 < len(rest) {
				for _, code := range rest[i+1] {
					r.code(code, st.child(), u)
				}
				return
			}
		}
		if len(hdoc) > 0 && !slices.ContainsFunc(rest, func(a []string) bool { return !strings.HasPrefix(one(a), "-") }) {
			for _, code := range hdoc {
				r.code(code, st.child(), u)
			}
			return
		}
	}
	if neutral[cmd] {
		return
	}
	if skip, ok := files[cmd]; ok {
		r.fileCmd(cmd, skip, rest, st, u, piped, fromPipe)
		return
	}
	r.program(cmd, rest, st, u, hdoc)
}

func (r *router) code(code string, st *state, u *unit) {
	if strings.Contains(code, unknown) {
		r.mentions(code, st, u)
		r.runsHere(st, u)
		for _, c := range st.cwd {
			if !r.onNode(c) {
				u.no("the code to run is known only at run time")
			}
		}
		return
	}
	if err := r.source(strings.ReplaceAll(code, glob, "*"), st, u); err != nil {
		u.no("the inner command does not parse: %v", err)
	}
}

func (r *router) cd(cmd string, args [][]string, st *state, u *unit) {
	for len(args) > 0 && (one(args[0]) == "--" || one(args[0]) == "-P" || one(args[0]) == "-L") {
		args = args[1:]
	}
	was := st.cwd
	var now []string
	switch {
	case len(args) == 0 && cmd == "cd":
		args = [][]string{{home}}
		fallthrough
	case len(args) > 0 && one(args[0]) != "-":
		if len(args) == 0 {
			now = []string{unknown}
			break
		}
		for _, c := range was {
			for _, v := range args[0] {
				if strings.HasPrefix(v, "/") && !strings.HasPrefix(v+"/", "/nod/") && r.onNode(c) && !st.entered && !r.worked(u) {
					n := r.place(c)
					u.no("cd %s from %s could mean %s or the hive. Use cd /nod/%s%s for the node, or hm exec hive -- ... for the hive", v, n, n, n, v)
				}
				abs, err := r.at(c, v)
				if err != "" {
					u.no("%s", err)
					return
				}
				if p := r.place(abs); strings.HasPrefix(p, "!") {
					r.add(&u.named, u, p)
				}
				if strings.HasPrefix(v, "/nod/") {
					st.entered = true
				}
				now = union(now, []string{abs})
			}
		}
	default:
		now = st.old
	}
	if cmd == "pushd" {
		st.stack = append(st.stack, was)
	}
	st.old, st.cwd = was, now
}

func (r *router) worked(u *unit) bool {
	for _, x := range append(slices.Clone(r.units), u) {
		if len(x.named)+len(x.runs) > 0 {
			return true
		}
	}
	return false
}

func (r *router) option(v string, st *state, u *unit) {
	if _, val, ok := strings.Cut(v, "="); ok && strings.HasPrefix(val, "/") {
		r.name([]string{val}, st, u)
	} else if i := strings.Index(v, "/nod/"); i == 2 {
		r.name([]string{v[2:]}, st, u)
	}
}

var number = regexp.MustCompile(`^[+-]?[0-9]+[a-zA-Z]?$`)

func (r *router) fileCmd(cmd string, skip int, args [][]string, st *state, u *unit, piped, fromPipe bool) {
	named, unknowns, onlyPaths := false, false, false
	for i := 0; i < len(args); i++ {
		v := one(args[i])
		if !onlyPaths && v == "--" {
			onlyPaths = true
			continue
		}
		if !onlyPaths && len(v) > 1 && v[0] == '-' {
			r.option(v, st, u)
			last := v[len(v)-1:]
			if !strings.HasPrefix(v, "--") && len(v) == 2 && strings.Contains(optArg[cmd], last) {
				if last == "e" && skip == 1 {
					skip = 0
				}
				i++
			} else if v == "-f" && (skip == 1 && cmd != "rg" && cmd != "chmod" && cmd != "chown" || cmd == "grep") && i+1 < len(args) {
				skip = 0
				i++
				r.name(args[i], st, u)
			} else if cmd == "rg" && v == "--files" {
				skip = 0
			}
			continue
		}
		if skip > 0 {
			skip--
			continue
		}
		if number.MatchString(v) || strings.Contains(v, "{}") {
			continue
		}
		if slices.ContainsFunc(args[i], func(x string) bool { return strings.HasPrefix(x, unknown) }) {
			unknowns = true
		}
		named = r.name(args[i], st, u) || named
	}
	r.touches(st, u, named, unknowns, (piped && filters[cmd]) || fromPipe)
}

// touches: a file command runs where its paths are; without paths, or on a node, where the shell is.
func (r *router) touches(st *state, u *unit, named, unknowns, fed bool) {
	for _, c := range st.cwd {
		if r.onNode(c) || r.place(c) == maybe || unknowns || (!named && !fed) {
			r.add(&u.runs, u, r.place(c))
		}
	}
}

func (r *router) find(args [][]string, st *state, u *unit) {
	named, i := false, 0
	unknowns := false
	for ; i < len(args); i++ {
		v := one(args[i])
		if v == "-L" || v == "-H" || v == "-P" {
			continue
		}
		if strings.HasPrefix(v, "-") || v == "(" || v == "!" {
			break
		}
		unknowns = unknowns || strings.HasPrefix(v, unknown)
		named = r.name(args[i], st, u) || named
	}
	r.touches(st, u, named, unknowns, false)
	for ; i < len(args); i++ {
		switch v := one(args[i]); v {
		case "-newer", "-samefile", "-fprint", "-fls":
			if i+1 < len(args) {
				r.name(args[i+1], st, u)
			}
		case "-exec", "-ok", "-execdir", "-okdir":
			j := i + 1
			for j < len(args) && one(args[j]) != ";" && one(args[j]) != "+" {
				j++
			}
			r.run(args[i+1:j], st, u, true, true, nil)
			i = j
		}
	}
}

func (r *router) program(cmd string, args [][]string, st *state, u *unit, hdoc []string) {
	u.program = true
	here := st
	mine := &unit{}
	skip := 0
	for i := 0; i < len(args); i++ {
		v := one(args[i])
		next := i+1 < len(args)
		switch {
		case next && ((v == "-C" && (cmd == "git" || cmd == "make" || cmd == "tar" || cmd == "npm" || cmd == "pnpm")) || (v == "--prefix" && cmd == "npm") || (v == "--cwd" && cmd == "yarn")):
			here = here.copy()
			here.entered = true
			r.cd("cd", args[i+1:i+2], here, mine)
			i++
			continue
		case next && cmd == "git" && (v == "-m" || v == "--message" || v == "-am" || v == "--grep"):
			i++
			continue
		case cmd == "git" && v == "grep":
			skip = 1
			continue
		case next && interpreters[cmd] && (v == "-c" || v == "-e" || v == "-p"):
			for _, x := range args[i+1] {
				r.mentions(x, here, mine)
			}
			i++
			continue
		case strings.HasPrefix(v, "-"):
			r.option(v, here, mine)
			continue
		case skip > 0:
			skip--
			continue
		}
		for _, x := range args[i] {
			switch {
			case strings.ContainsAny(x, " \n\t") && !strings.HasPrefix(x, "/"):
				r.mentions(x, here, mine)
			case strings.HasPrefix(x, "/") || strings.HasPrefix(x, home) || strings.HasPrefix(x, ".") || strings.Contains(x, "/") && !strings.Contains(x, ":") || regexp.MustCompile(`^[\w-]+\.\w+$`).MatchString(x):
				r.name([]string{x}, here, mine)
			default:
				r.mentions(x, here, mine)
			}
		}
	}
	if interpreters[cmd] || shells[cmd] {
		for _, h := range hdoc {
			r.mentions(h, here, mine)
		}
	}
	r.runsHere(here, mine)
	if len(mine.runs) == 1 && mine.runs[0] == hive && len(mine.named) == 1 && slices.Contains(r.nodes, mine.named[0]) {
		mine.no("%s would run in the hive but works on %s. Start with cd /nod/%s/... && to run it there", cmd, mine.named[0], mine.named[0])
	}
	if mine.refuse != "" {
		u.no("%s", mine.refuse)
	}
	u.named, u.runs = union(u.named, mine.named), union(u.runs, mine.runs)
}
