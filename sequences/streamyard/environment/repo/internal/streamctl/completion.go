package streamctl

// Shell completion (`streamctl completion bash|zsh`), and the table of words it completes: each
// command's subcommands, flags and the kind of name its arguments take. The table is also where
// subcommands added to a command registered in another file (extend) are recorded, so a new
// subcommand cannot be added without its completion.

import (
	"context"
	"fmt"
	"io"
	"sort"
	"strings"

	"streamyard/internal/deploy"
	"streamyard/internal/verifysink"
	"streamyard/pkg/dlq"
	"streamyard/pkg/registry"
	"streamyard/pkg/topics"
)

func init() {
	register("completion", "completion bash|zsh: a shell completion script with this repository's topics, groups and subjects", runCompletion)
}

type runFunc = func(ctx context.Context, c *cli, args []string) error

// extension is a subcommand added to a command that another file registers.
type extension struct {
	usage string
	run   runFunc
}

// extensions holds the added subcommands by command, then by subcommand.
var extensions = map[string]map[string]extension{}

// extend adds the subcommand sub to the registered command name. `streamctl name sub ...` runs
// run with the arguments other than sub; everything else reaches the command as before, with the
// same output and errors. The command's help line gains the usage.
//
// The command must be registered already. Go runs a package's init functions in the order of its
// file names, so extend is called only from files that sort after the command's own
// (TestEveryExtensionIsReachable checks it).
func extend(name, sub, usage string, run runFunc) {
	base, ok := commands[name]
	if !ok {
		panic(fmt.Sprintf("streamctl: extend %s %s: command %s is not registered yet", name, sub, name))
	}
	subs := extensions[name]
	if subs == nil {
		subs = map[string]extension{}
		extensions[name] = subs
		own := base.run
		base.run = func(ctx context.Context, c *cli, args []string) error {
			if i := subcommandAt(args); i >= 0 {
				if x, ok := extensions[name][args[i]]; ok {
					rest := append(append([]string{}, args[:i]...), args[i+1:]...)
					return x.run(ctx, c, rest)
				}
			}
			return own(ctx, c, args)
		}
	}
	if _, dup := subs[sub]; dup {
		panic(fmt.Sprintf("streamctl: %s %s added twice", name, sub))
	}
	subs[sub] = extension{usage: usage, run: run}
	base.summary += " | " + usage
	commands[name] = base
}

// subcommandAt returns the index of the first argument that is not a flag (the value of --repo
// is skipped), or -1.
func subcommandAt(args []string) int {
	for i := 0; i < len(args); i++ {
		a := args[i]
		switch {
		case a == "--repo" || a == "-repo":
			i++
		case strings.HasPrefix(a, "-"):
		default:
			return i
		}
	}
	return -1
}

// Kinds of words an argument or a flag's value takes. Each is read from the repository when the
// script is generated (completionWords).
const (
	wordTopics     = "topics"
	wordGroups     = "groups"
	wordServices   = "services"
	wordSubjects   = "subjects"
	wordSpecs      = "specs"
	wordComponents = "components"
	wordReasons    = "reasons"
	wordShells     = "shells"
)

// completionSpec is what one command completes.
type completionSpec struct {
	subs  []string          // subcommands, in the order help gives them
	args  string            // the kind of word its other arguments take ("" for none)
	flags []string          // its flags
	vals  map[string]string // flag -> the kind of word its value takes
}

// completions is every command's completion. TestEveryCommandCompletes requires an entry for
// each registered command and each extension.
var completions = map[string]completionSpec{
	"alerts":        {flags: []string{"--scrape", "--over"}, vals: map[string]string{"--scrape": "", "--over": ""}},
	"check-schemas": {flags: []string{"--reader"}},
	"completion":    {args: wordShells},
	"db":            {subs: []string{"sum"}},
	"deploy": {flags: []string{"--all", "--component", "--rehearse"},
		vals: map[string]string{"--component": wordComponents}},
	"dev":    {subs: []string{"seed"}},
	"doctor": {flags: []string{"--only", "--verbose"}},
	"dlq": {subs: []string{"redrive", "stats"}, args: wordGroups,
		flags: []string{"--reason", "--dry-run", "--by"}, vals: map[string]string{"--reason": wordReasons}},
	"down":           {},
	"finance":        {subs: []string{"export"}, flags: []string{"--day"}},
	"finance-status": {flags: []string{"--day", "--from", "--to", "--runs", "--check"}},
	"gen":            {},
	"groups": {subs: []string{"list", "describe", "lag", "report"}, args: wordGroups,
		flags: []string{"--topic", "--all", "--json"}, vals: map[string]string{"--topic": wordTopics}},
	"inspect": {args: wordTopics,
		flags: []string{"--partition", "--offset", "--from-group", "--from-time", "--key", "--key-prefix", "--store",
			"--count", "--decode", "--show-broker-time", "--tombstones", "--scan"},
		vals: map[string]string{"--from-group": wordGroups}},
	"inspect-dlq": {args: wordGroups, flags: []string{"--reason", "--count"}, vals: map[string]string{"--reason": wordReasons}},
	"lag":         {args: wordGroups, flags: []string{"--watch", "--wait", "--max", "--all"}},
	"ops":         {subs: []string{"list", "lint", "plan"}},
	"produce": {args: wordTopics, flags: []string{"--namespace", "--schema-version", "--partition", "--key"},
		vals: map[string]string{"--namespace": ""}},
	"replay": {flags: []string{"--group", "--from", "--topic", "--note"},
		vals: map[string]string{"--group": wordGroups, "--topic": wordTopics}},
	"sandbox":     {subs: []string{"create", "drop", "list"}},
	"schemas":     {subs: []string{"list", "show", "id", "diff", "history"}, args: wordSubjects, flags: []string{"--versions"}},
	"status":      {},
	"stores":      {subs: []string{"list"}},
	"topics":      {subs: []string{"list", "describe", "show"}, args: wordTopics, flags: []string{"--all-configs"}},
	"up":          {flags: []string{"--only"}, vals: map[string]string{"--only": wordServices}},
	"verify":      {},
	"verify-sink": {args: wordSpecs, flags: []string{"--from", "--to"}},
	"warehouses":  {subs: []string{"list"}},
}

// completionWords reads each kind of word from the repository at root: logical names, as every
// command takes them (in a sandbox the namespace is added by pkg/topics, never typed).
func completionWords(root string) (map[string][]string, error) {
	words := map[string][]string{
		wordComponents: append([]string{}, deploy.Components...),
		wordReasons:    {dlq.ReasonInvalid, dlq.ReasonUndecodable, dlq.ReasonLate},
		wordShells:     {"bash", "zsh"},
	}
	cat, err := topics.Load(root)
	if err != nil {
		return nil, err
	}
	svcs, err := topics.LoadServices(root)
	if err != nil {
		return nil, err
	}
	reg, err := dlq.LoadRegistry(root)
	if err != nil {
		return nil, err
	}
	set := func(kind string, names ...string) {
		seen := map[string]bool{}
		for _, n := range words[kind] {
			seen[n] = true
		}
		for _, n := range names {
			if n != "" && !seen[n] {
				seen[n] = true
				words[kind] = append(words[kind], n)
			}
		}
	}
	set(wordTopics, cat.Names()...)
	set(wordTopics, reg.TopicNames()...)
	set(wordGroups, svcs.Groups()...)
	for _, e := range reg.Topics {
		set(wordGroups, e.Group)
	}
	for _, s := range svcs.Services {
		set(wordServices, s.Name)
	}
	for _, t := range cat.Topics {
		set(wordSubjects, t.ValueSubject)
	}
	if owned, err := registry.LocalSubjects(root); err == nil {
		for s := range owned {
			set(wordSubjects, s)
		}
	}
	if readers, err := registry.Readers(root); err == nil {
		for s := range readers {
			set(wordSubjects, s)
		}
	}
	if specs, err := verifysink.Names(); err == nil {
		set(wordSpecs, specs...)
	}
	for _, k := range []string{wordTopics, wordGroups, wordServices, wordSubjects, wordSpecs} {
		sort.Strings(words[k])
	}
	return words, nil
}

func runCompletion(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("completion"), args)
	if err != nil {
		return err
	}
	if len(pos) != 1 || (pos[0] != "bash" && pos[0] != "zsh") {
		return usage("usage: streamctl completion bash|zsh (then: source <(bin/streamctl completion bash))")
	}
	root := c.repo()
	words, err := completionWords(root)
	if err != nil {
		return fmt.Errorf("completion: %w", err)
	}
	if pos[0] == "zsh" {
		fmt.Fprint(c.out, "# zsh: completion through bash's (bashcompinit).\nautoload -U +X compinit && compinit\nautoload -U +X bashcompinit && bashcompinit\n")
	}
	writeBashCompletion(c.out, root, words)
	return nil
}

// writeBashCompletion writes the bash script: the word lists, then one case per command.
func writeBashCompletion(w io.Writer, root string, words map[string][]string) {
	fmt.Fprintf(w, "# streamctl completion, generated by `streamctl completion` from the repository at %s.\n", root)
	fmt.Fprintf(w, "# Names come from %s, %s, %s, schemas/ and the verify-sink specs:\n", topics.Path, topics.ServicesPath, dlq.RegistryPath)
	fmt.Fprintf(w, "# generate it again after adding a topic, a service or a subject.\n")
	kinds := make([]string, 0, len(words))
	for k := range words {
		kinds = append(kinds, k)
	}
	sort.Strings(kinds)
	for _, k := range kinds {
		fmt.Fprintf(w, "_streamctl_%s='%s'\n", k, strings.Join(words[k], " "))
	}
	names := make([]string, 0, len(commands))
	for n := range commands {
		names = append(names, n)
	}
	sort.Strings(names)
	fmt.Fprintf(w, "_streamctl_commands='%s help'\n", strings.Join(names, " "))
	fmt.Fprint(w, `
_streamctl() {
    local cur prev cmd i words
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    cmd=""
    for ((i = 1; i < COMP_CWORD; i++)); do
        case "${COMP_WORDS[i]}" in
            --repo) ((i++)) ;;
            -*) ;;
            *) [ -z "$cmd" ] && cmd="${COMP_WORDS[i]}" ;;
        esac
    done
    if [ "$prev" = "--repo" ]; then
        COMPREPLY=($(compgen -d -- "$cur"))
        return
    fi
    if [ -z "$cmd" ]; then
        COMPREPLY=($(compgen -W "$_streamctl_commands --repo" -- "$cur"))
        return
    fi
    case "$cmd" in
`)
	for _, n := range names {
		spec, ok := completions[n]
		if !ok {
			continue
		}
		fmt.Fprintf(w, "    %s)\n", n)
		if len(spec.vals) > 0 {
			fmt.Fprintf(w, "        case \"$prev\" in\n")
			flags := make([]string, 0, len(spec.vals))
			for f := range spec.vals {
				flags = append(flags, f)
			}
			sort.Strings(flags)
			for _, f := range flags {
				if kind := spec.vals[f]; kind != "" {
					fmt.Fprintf(w, "            %s) COMPREPLY=($(compgen -W \"$_streamctl_%s\" -- \"$cur\")); return ;;\n", f, kind)
				} else {
					fmt.Fprintf(w, "            %s) return ;;\n", f)
				}
			}
			fmt.Fprintf(w, "        esac\n")
		}
		list := append([]string{}, spec.subs...)
		if spec.args != "" {
			list = append(list, "$_streamctl_"+spec.args)
		}
		fmt.Fprintf(w, "        if [[ \"$cur\" == -* ]]; then words='%s --repo'; else words=\"%s\"; fi\n",
			strings.Join(spec.flags, " "), strings.Join(list, " "))
		fmt.Fprintf(w, "        ;;\n")
	}
	fmt.Fprint(w, `    *) words="" ;;
    esac
    COMPREPLY=($(compgen -W "$words" -- "$cur"))
}
complete -F _streamctl streamctl
complete -F _streamctl bin/streamctl
complete -F _streamctl ./bin/streamctl
`)
}
