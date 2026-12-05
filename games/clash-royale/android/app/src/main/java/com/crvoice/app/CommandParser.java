package com.crvoice.app;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/** Natural callout -> list of actions. Line-for-line port of parser.py (and web/parser.js). */
public final class CommandParser {
    public static final class Action {
        public String kind;       // play | cancel | repeat | cycle
        public String card;       // null for "card two ..."
        public Integer slot;      // 0..3 for "card two ..."
        public String pos;

        Action(String kind) { this.kind = kind; }

        Action(String card, Integer slot, String pos) { this.kind = "play"; this.card = card; this.slot = slot; this.pos = pos; }

        public Action copy() { Action a = new Action(kind); a.card = card; a.slot = slot; a.pos = pos; return a; }
    }

    static final Pattern SPLIT = Pattern.compile("\\b(?:then|and then|and|after that|also|next)\\b|[,;.]");
    static final Set<String> FILLER = new HashSet<>(Arrays.asList("drop", "play", "put", "place", "deploy", "send", "use",
            "cast", "throw", "in", "the", "on", "at", "to", "a", "of", "it", "please", "now", "go", "my", "our"));
    /** Words that mean "on the enemy's side / attack them". */
    static final Set<String> ENEMY_WORDS = new HashSet<>(Arrays.asList("enemy", "enemies", "enemys", "their", "theirs",
            "opponent", "opponents", "opposite", "his", "them", "rival", "attack"));
    static final Set<String> OWN_WORDS = new HashSet<>(Arrays.asList("my", "our", "own", "mine"));
    static final Set<String> CENTRE_WORDS = new HashSet<>(Arrays.asList("middle", "center", "centre", "mid", "central", "main"));
    /** Words that only qualify a place ("enemy ...", "my ..."): a command that ends on one of these is not finished yet. */
    static final Set<String> MODIFIER_WORDS = new HashSet<>();
    static {
        MODIFIER_WORDS.addAll(ENEMY_WORDS);
        MODIFIER_WORDS.addAll(OWN_WORDS);
    }
    static final Set<String> POS_WORDS = new HashSet<>(Arrays.asList("left", "right", "bridge", "middle", "center", "centre",
            "mid", "central", "main", "king", "tower", "towers", "behind", "back", "front", "lane", "enemy", "enemies",
            "enemys", "their", "theirs", "opponent", "opponents", "opposite", "them", "rival", "attack", "own", "mine"));
    public static final List<String> COMMON_WORDS = Arrays.asList("then", "and", "after", "that", "also", "next", "their",
            "his", "cancel", "stop", "clear", "again", "same", "repeat", "cycle", "card", "slot", "first", "second", "third",
            "fourth", "one", "two", "three", "four");

    private final Cards cards;

    public CommandParser(Cards cards) { this.cards = cards; }

    static boolean any(Set<String> w, String... xs) { for (String x : xs) if (w.contains(x)) return true; return false; }

    static Pattern wordRe(String p) { return Pattern.compile("\\b" + Pattern.quote(p) + "\\b"); }

    static Set<String> words(String s) {
        Set<String> w = new HashSet<>();
        for (String x : s.trim().split("\\s+")) if (!x.isEmpty()) w.add(x);
        return w;
    }

    // rapidfuzz partial_ratio: best Indel similarity of the shorter string against windows of the longer
    static int lcs(String a, String b) {
        int[] prev = new int[b.length() + 1], cur = new int[b.length() + 1];
        for (int i = 1; i <= a.length(); i++) {
            cur[0] = 0;
            for (int j = 1; j <= b.length(); j++)
                cur[j] = a.charAt(i - 1) == b.charAt(j - 1) ? prev[j - 1] + 1 : Math.max(prev[j], cur[j - 1]);
            int[] t = prev; prev = cur; cur = t;
        }
        return prev[b.length()];
    }

    static double partialRatio(String s1, String s2) {
        if (s1.isEmpty() || s2.isEmpty()) return 0;
        if (s1.length() > s2.length()) { String t = s1; s1 = s2; s2 = t; }
        int m = s1.length(), n = s2.length();
        double best = 0;
        for (int i = 1; i < m; i++) {
            best = Math.max(best, score(s1, s2.substring(0, i)));
            best = Math.max(best, score(s1, s2.substring(n - i)));
        }
        for (int i = 0; i + m <= n; i++) {
            best = Math.max(best, score(s1, s2.substring(i, i + m)));
            if (best >= 100) break;
        }
        return best;
    }

    static double score(String s1, String sub) { return 200.0 * lcs(s1, sub) / (s1.length() + sub.length()); }

    String[] findCard(String seg, Collection<String> deck) {
        List<String[]> phrases = new ArrayList<>();
        for (String[] pc : cards.allPhrases()) if (deck == null || deck.contains(pc[1])) phrases.add(pc);
        for (String[] pc : phrases) if (wordRe(pc[0]).matcher(seg).find()) return new String[]{pc[1], pc[0]};
        StringBuilder q = new StringBuilder();
        for (String w : seg.split(" ")) if (!w.isEmpty() && !FILLER.contains(w) && !POS_WORDS.contains(w)) q.append(q.length() > 0 ? " " : "").append(w);
        if (q.length() == 0) return null;
        String[] best = null;
        double bs = -1;
        for (String[] pc : phrases) {
            if (pc[0].length() < 4) continue;
            double s = partialRatio(q.toString(), pc[0]);
            if (s > bs) { bs = s; best = new String[]{pc[1], pc[0]}; }
        }
        return bs >= 80 ? best : null;
    }

    static boolean anyIn(Set<String> w, Set<String> xs) { for (String x : w) if (xs.contains(x)) return true; return false; }

    /**
     * Where to play. "enemy / their / opponent / attack" means their side of the arena:
     *   spell + enemy (+ centre / middle)      -> enemy king tower   ("fireball enemy centre", "arrows to the enemy")
     *   spell + enemy + left / right            -> that enemy princess tower ("fireball enemy left")
     *   "centre tower" / "middle tower" / king  -> king tower (the enemy's for spells, unless "my" / "own")
     *   troop + enemy                           -> as far forward as allowed (the bridge)
     */
    String findPosition(String seg, String card) {
        Set<String> w = words(seg);
        boolean spell = card != null && cards.canGoAnywhere(card);
        boolean own = anyIn(w, OWN_WORDS);
        boolean enemy = !own && anyIn(w, ENEMY_WORDS);
        boolean centre = anyIn(w, CENTRE_WORDS);
        boolean tower = w.contains("tower") || w.contains("towers");
        String side = w.contains("left") ? "left" : w.contains("right") ? "right" : null;
        if (w.contains("bridge")) return (side == null ? "left" : side) + " bridge";
        if (any(w, "behind", "back")) {
            if (w.contains("king")) return "behind king";
            if (tower && side != null) return "behind " + side + " tower";
            return side != null ? "back " + side : "behind king";
        }
        // the centre tower is the king tower
        if (w.contains("king") || (tower && side == null && centre))
            return enemy || (spell && !own) ? "enemy king" : "front king";
        if (tower) {
            if (side == null) side = "left";
            return enemy || (spell && !own) ? "enemy " + side + " tower" : side + " tower";
        }
        if (side != null) {
            if (!enemy) return side;
            return spell ? "enemy " + side + " tower" : "enemy " + side;
        }
        if (enemy) return spell ? "enemy king" : "enemy middle";
        return "middle";
    }

    static String normalize(String t) {
        t = t.toLowerCase(java.util.Locale.ROOT).replace("-", " ").replace("p.e.k.k.a", "pekka");
        return t.replaceAll("[^a-z ,;.]", " ");
    }

    public List<Action> parse(String text, Collection<String> deck) {
        List<Action> actions = new ArrayList<>();
        for (String raw : SPLIT.split(normalize(text))) {
            String seg = raw.trim().replaceAll("\\s+", " ");
            if (seg.isEmpty()) continue;
            Set<String> w = words(seg);
            if (any(w, "cancel", "stop", "clear")) { actions.add(new Action("cancel")); continue; }
            if (any(w, "again", "repeat") || seg.equals("same")) { actions.add(new Action("repeat")); continue; }
            if (w.contains("cycle")) { actions.add(new Action("cycle")); continue; }
            Map.Entry<String, Integer> slot = null;
            for (Map.Entry<String, Integer> e : cards.slots.entrySet()) if (wordRe(e.getKey()).matcher(seg).find()) { slot = e; break; }
            if (slot != null) {
                actions.add(new Action(null, slot.getValue(), findPosition(seg.replace(slot.getKey(), " "), null)));
                continue;
            }
            String[] cp = findCard(seg, deck);
            if (cp == null) {
                Action last = actions.isEmpty() ? null : actions.get(actions.size() - 1);
                boolean hasPos = false;
                for (String x : w) if (POS_WORDS.contains(x)) hasPos = true;
                if (last != null && last.kind.equals("play") && hasPos)
                    actions.add(new Action(last.card, null, findPosition(seg, last.card)));
                continue;
            }
            String rest = wordRe(cp[1]).matcher(seg).replaceAll(" ");
            actions.add(new Action(cp[0], null, findPosition(rest, cp[0])));
        }
        return actions;
    }

    public static String describe(List<Action> acts) {
        StringBuilder b = new StringBuilder();
        for (Action a : acts) {
            if (b.length() > 0) b.append("  →  ");
            if (!a.kind.equals("play")) { b.append(a.kind.toUpperCase(java.util.Locale.ROOT)); continue; }
            String name = a.card != null ? a.card : a.slot != null ? "card " + (a.slot + 1) : "?";
            b.append(name.toUpperCase(java.util.Locale.ROOT)).append(" @ ").append(a.pos);
        }
        return b.length() == 0 ? "(no command understood)" : b.toString();
    }

    /** A complete command: at least one play with a card and a place word (used to cut a stalled utterance early). */
    public boolean complete(String text, Collection<String> deck) { return complete(text, deck, false); }

    /**
     * strict (used to cut a stalled utterance early): the command must not end on a word that only qualifies a place,
     * so "arrows to the enemy ..." keeps listening for "middle" / "left"; when the speaker really stops there it is
     * still played (non-strict).
     */
    public boolean complete(String text, Collection<String> deck, boolean strict) {
        List<Action> a = parse(text, deck);
        if (a.isEmpty()) return false;
        Action l = a.get(a.size() - 1);
        if (!l.kind.equals("play")) return true;
        String[] ws = normalize(text).trim().split("[\\s,;.]+");
        if (strict && ws.length > 0 && (MODIFIER_WORDS.contains(ws[ws.length - 1]) || FILLER.contains(ws[ws.length - 1])))
            return false;
        for (String x : ws) if (POS_WORDS.contains(x)) return true;
        return false;
    }
}
