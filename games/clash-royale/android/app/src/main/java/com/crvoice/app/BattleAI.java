package com.crvoice.app;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * AI mode: decides what to play from what is on screen (no Android code here, so it is unit-tested on the laptop).
 *   1 DEFEND   enemy troops on our half or about to cross: swarm -> small spell on them; one big unit -> a melee card
 *              in front of it; otherwise a ranged card behind the tower of that lane. A lane just defended is left
 *              alone for a moment unless the threat grows.
 *   2 PUNISH   a clump of enemies -> big spell on it (when we can afford it).
 *   3 ATTACK   tank (Giant ...) at the back of the weaker lane when elixir is high, ranged support behind it once it
 *              reaches the bridge, a big spell on the tower it is hitting; bridge pressure / cheap cycle so elixir
 *              is never wasted at 10.
 * Positions are normalised screen coordinates. Troops are only ever placed on our half.
 */
public final class BattleAI {
    public static final class Move {
        public final int slot;
        public final String card, why;
        public final float x, y;

        Move(int slot, String card, float x, float y, String why) { this.slot = slot; this.card = card; this.x = x; this.y = y; this.why = why; }

        @Override public String toString() { return String.format(Locale.US, "%s @ (%.2f,%.2f) - %s", card, x, y, why); }
    }

    static final Set<String> TANKS = set("giant", "golem", "royal giant", "goblin giant", "electro giant", "lava hound", "hog rider",
            "balloon", "ram rider", "battle ram", "giant skeleton", "elixir golem", "mega knight", "pekka", "royal hogs");
    static final Set<String> SMALL_SPELLS = set("arrows", "zap", "the log", "giant snowball", "barbarian barrel", "tornado",
            "royal delivery", "earthquake");
    static final Set<String> BIG_SPELLS = set("fireball", "poison", "rocket", "lightning", "freeze");
    static final Set<String> MELEE = set("mini pekka", "knight", "valkyrie", "pekka", "prince", "dark prince", "bandit", "lumberjack",
            "mega knight", "guards", "skeletons", "barbarians", "elite barbarians", "fisherman", "royal ghost", "goblins",
            "skeleton army", "ice golem", "monk", "golden knight", "mighty miner", "miner", "battle healer", "skeleton king");
    static final Set<String> RANGED = set("musketeer", "archers", "minions", "wizard", "baby dragon", "mega minion", "electro wizard",
            "ice wizard", "executioner", "hunter", "princess", "dart goblin", "firecracker", "bats", "minion horde", "inferno dragon",
            "spear goblins", "three musketeers", "witch", "night witch", "magic archer", "electro dragon", "archer queen", "flying machine",
            "zappies", "mother witch", "phoenix");

    static Set<String> set(String... s) { return new HashSet<>(Arrays.asList(s)); }

    private final Cards cards;
    private final Units.Arena a;
    private final float span;
    // memory between ticks
    private final long[] defendT = new long[2];
    private final int[] defendThreat = new int[2];
    private long tankT = -1, lastMoveT = -100000, spellTowerT = -100000;
    private int tankLane = -1, attackLane = -1, lastEnemyLane = -1;
    private final List<Units> recent = new ArrayList<>();
    // a slot keeps its card until it is played: the game greys out cards we can't afford and the template
    // matcher can't read a grey card, so remember what each slot holds
    private final String[] known = new String[4];
    private final long[] playedT = {-100000, -100000, -100000, -100000};
    private long startT = -1;

    public BattleAI(Cards cards, Units.Arena a) {
        this.cards = cards;
        this.a = a;
        this.span = a.towerY - a.river;
    }

    // ---------------------------------------------------------------- perception helpers
    int lane(float x) { return x < a.cx ? 0 : 1; }

    float laneX(int l) { return l == 0 ? a.lx : a.rx; }

    /** Detections flicker: every unit of the newest frame, plus units of the last ~0.7 s that it missed. */
    List<Units.Unit> merged(boolean enemy, long now) {
        List<Units.Unit> out = new ArrayList<>();
        for (int i = recent.size() - 1; i >= 0; i--) {
            Units u = recent.get(i);
            if (now - u.t > 700) continue;
            List<Units.Unit> add = new ArrayList<>();
            for (Units.Unit x : enemy ? u.enemy : u.mine) {
                boolean dup = false;
                for (Units.Unit o : out) if (Math.abs(o.x - x.x) < 0.04f && Math.abs(o.y - x.y) < 0.03f) { dup = true; break; }
                if (!dup) add.add(x);                                   // members of one swarm in one frame all count
            }
            out.addAll(add);
        }
        return out;
    }

    boolean ourSide(Units.Unit u) { return u.y > a.river - 0.015f; }

    /** About to cross: on their half, in the third nearest to the river. */
    boolean incoming(Units.Unit u) { return !ourSide(u) && u.y > a.enemySide(0.4f); }

    static final class Threat {
        int lane, ours, coming;
        float nearestY = -1, cx, cy;
        int cluster;

        int level() { return 2 * ours + coming; }
    }

    Threat threat(int l, List<Units.Unit> enemies) {
        Threat t = new Threat();
        t.lane = l;
        List<Units.Unit> in = new ArrayList<>();
        for (Units.Unit u : enemies) {
            if (lane(u.x) != l) continue;
            if (ourSide(u)) t.ours++;
            else if (incoming(u)) t.coming++;
            else continue;
            in.add(u);
            if (u.y > t.nearestY) t.nearestY = u.y;
        }
        // biggest clump (for spells): units within a spell radius of each other
        for (Units.Unit c : in) {
            int n = 0;
            float sx = 0, sy = 0;
            for (Units.Unit u : in) if (Math.abs(u.x - c.x) < 0.09f && Math.abs(u.y - c.y) < 0.06f) { n++; sx += u.x; sy += u.y; }
            if (n > t.cluster) { t.cluster = n; t.cx = sx / n; t.cy = sy / n; }
        }
        return t;
    }

    int minesNear(int l, List<Units.Unit> mine, float y, float dy) {
        int n = 0;
        for (Units.Unit u : mine) if (lane(u.x) == l && Math.abs(u.y - y) < dy) n++;
        return n;
    }

    // ---------------------------------------------------------------- hand helpers
    int slotOf(String[] hand, Set<String> group, float elixir, boolean anyCost) {
        int best = -1;
        for (int i = 0; i < 4; i++) {
            String c = hand[i];
            if (c == null || !group.contains(c)) continue;
            if (!anyCost && cards.cost(c) > elixir + 0.05f) continue;
            if (best < 0 || cards.cost(c) < cards.cost(hand[best])) best = i;
        }
        return best;
    }

    int slotWhere(String[] hand, float elixir, java.util.function.Predicate<String> ok) {
        int best = -1;
        for (int i = 0; i < 4; i++) {
            String c = hand[i];
            if (c == null || !ok.test(c) || cards.cost(c) > elixir + 0.05f) continue;
            if (best < 0 || cards.cost(c) < cards.cost(hand[best])) best = i;
        }
        return best;
    }

    boolean isTank(String c) { return TANKS.contains(c) || (cards.type(c).equals("T") && cards.cost(c) >= 5 && !RANGED.contains(c) && !MELEE.contains(c)); }

    boolean isSpell(String c) { return cards.canGoAnywhere(c); }

    boolean isRanged(String c) { return RANGED.contains(c); }

    boolean isMelee(String c) { return MELEE.contains(c) || (cards.type(c).equals("T") && !isTank(c) && !isRanged(c)); }

    // ---------------------------------------------------------------- placement (always legal)
    float clampX(float x) { return Math.max(0.07f, Math.min(0.93f, x)); }

    /** Troops: our half only, between the river edge and behind the king tower. */
    float troopY(float y) { return Math.max(a.river + 0.27f * span, Math.min(a.kingY + 0.3f * span, y)); }

    float spellY(float y) { return Math.max(a.enemyKingY, Math.min(a.kingY, y)); }

    Move troop(String[] hand, int slot, float x, float y, String why) { return new Move(slot, hand[slot], clampX(x), troopY(y), why); }

    Move spell(String[] hand, int slot, float x, float y, String why) { return new Move(slot, hand[slot], clampX(x), spellY(y), why); }

    // ---------------------------------------------------------------- the decision
    /** One tick. Returns a move, or null to wait. hand: 4 card names (null = unknown). */
    public Move decide(String[] seen, float elixir, Units u, long now) {
        if (startT < 0) startT = now;
        if (u != null) { recent.add(u); while (recent.size() > 6) recent.remove(0); }
        String[] hand = new String[4];
        for (int i = 0; i < 4; i++) {
            if (seen[i] != null && now - playedT[i] > 1200) known[i] = seen[i];
            hand[i] = seen[i] != null ? seen[i] : now - playedT[i] > 1200 ? known[i] : null;
        }
        if (now - lastMoveT < 900) return null;                          // let the last card land and the hand refresh
        List<Units.Unit> enemies = merged(true, now), mine = merged(false, now);
        Move m = defend(hand, elixir, enemies, mine, now);
        if (m == SAVE) return null;                                      // saving elixir for the right answer
        if (m == null) m = punish(hand, elixir, enemies, now);
        if (m == null) m = attack(hand, elixir, enemies, mine, now);
        if (m != null) { lastMoveT = now; playedT[m.slot] = now; known[m.slot] = null; }
        return m;
    }

    /** defend() result meaning "a threat is coming and the right card needs more elixir: spend nothing now". */
    static final Move SAVE = new Move(-1, "", 0, 0, "save");

    Move defend(String[] hand, float elixir, List<Units.Unit> enemies, List<Units.Unit> mine, long now) {
        Threat[] th = {threat(0, enemies), threat(1, enemies)};
        Threat t = th[0].level() >= th[1].level() ? th[0] : th[1];
        if (t.level() == 0) return null;
        int l = t.lane;
        lastEnemyLane = l;
        boolean urgent = t.ours > 0 && t.nearestY > a.towerY - 0.55f * span;      // close to our tower
        if (t.ours == 0 && t.coming < 2 && !(t.coming == 1 && t.nearestY > a.enemySide(0.2f))) return null;
        // already answered this push? wait unless it grew or got close with nobody of ours there
        if (now - defendT[l] < 3200 && t.level() <= defendThreat[l] + 1
                && !(urgent && minesNear(l, mine, t.nearestY, 0.12f) == 0)) return null;
        int slot;
        Move m = null;
        // swarm coming and a small spell in hand that we can't afford yet: save for it (piecemeal troops just die)
        if (t.cluster >= 3 && slotOf(hand, SMALL_SPELLS, elixir, false) < 0 && (slot = slotOf(hand, SMALL_SPELLS, elixir, true)) >= 0
                && cards.cost(hand[slot]) - elixir < 2.2f && !(urgent && minesNear(l, mine, t.nearestY, 0.15f) == 0 && elixir >= 5))
            return SAVE;
        // swarm -> small spell on the clump
        if (t.cluster >= 3 && (slot = slotOf(hand, SMALL_SPELLS, elixir, false)) >= 0)
            m = spell(hand, slot, t.cx, t.cy + 0.01f, String.format(Locale.US, "defend %s: %d enemies clumped - %s on them", side(l), t.cluster, hand[slot]));
        else if (t.cluster >= 3 && elixir >= 5 && (slot = slotOf(hand, BIG_SPELLS, elixir, false)) >= 0)
            m = spell(hand, slot, t.cx, t.cy, String.format(Locale.US, "defend %s: %d enemies clumped - %s", side(l), t.cluster, hand[slot]));
        if (m == null) {
            float ey = t.nearestY < 0 ? a.river : t.nearestY;
            boolean single = t.ours + t.coming <= 2 && t.cluster < 3;   // melee is for a lone attacker, never a swarm
            // a big single unit (tank) close to us -> high-damage melee in front of it; else ranged behind the tower
            if (single && (slot = slotWhere(hand, elixir, this::isMelee)) >= 0)
                m = troop(hand, slot, laneX(l), Math.max(ey + 0.3f * span, a.river + 0.35f * span),
                        String.format(Locale.US, "defend %s: %s in front of the attacker", side(l), hand[slot]));
            else if ((slot = slotWhere(hand, elixir, this::isRanged)) >= 0)
                m = troop(hand, slot, laneX(l) + (a.cx - laneX(l)) * 0.45f, a.towerY + 0.12f * span,
                        String.format(Locale.US, "defend %s: %s behind the tower", side(l), hand[slot]));
            else if ((slot = slotWhere(hand, elixir, this::isMelee)) >= 0)
                m = troop(hand, slot, laneX(l), Math.max(ey + 0.3f * span, a.river + 0.35f * span),
                        String.format(Locale.US, "defend %s: %s", side(l), hand[slot]));
            else if ((slot = slotWhere(hand, elixir, c -> cards.type(c).equals("B"))) >= 0)
                m = troop(hand, slot, a.cx + (laneX(l) - a.cx) * 0.3f, a.river + 0.6f * span,
                        String.format(Locale.US, "defend %s: %s pulls them to the middle", side(l), hand[slot]));
            else if (urgent && (slot = slotWhere(hand, elixir, c -> !isSpell(c))) >= 0)
                m = troop(hand, slot, laneX(l), Math.max(ey + 0.3f * span, a.river + 0.35f * span),
                        String.format(Locale.US, "defend %s (urgent): %s", side(l), hand[slot]));
        }
        if (m != null) { defendT[l] = now; defendThreat[l] = t.level(); attackLane = l; }   // counter-push where we defended
        return m;
    }

    Move punish(String[] hand, float elixir, List<Units.Unit> enemies, long now) {
        if (elixir < 7) return null;
        // clump of 3+ enemies anywhere on their half near the river (supporting a push / defending one)
        Threat best = null;
        for (int l = 0; l < 2; l++) {
            Threat t = new Threat();
            List<Units.Unit> in = new ArrayList<>();
            for (Units.Unit u : enemies) if (lane(u.x) == l && !ourSide(u) && u.y > a.enemyTowerY + 0.02f) in.add(u);
            for (Units.Unit c : in) {
                int n = 0;
                float sx = 0, sy = 0;
                for (Units.Unit x : in) if (Math.abs(x.x - c.x) < 0.09f && Math.abs(x.y - c.y) < 0.06f) { n++; sx += x.x; sy += x.y; }
                if (n > t.cluster) { t.cluster = n; t.cx = sx / n; t.cy = sy / n; t.lane = l; }
            }
            if (t.cluster >= 3 && (best == null || t.cluster > best.cluster)) best = t;
        }
        if (best == null) return null;
        int slot = slotOf(hand, BIG_SPELLS, elixir, false);
        if (slot < 0) slot = slotOf(hand, SMALL_SPELLS, elixir, false);
        if (slot < 0) return null;
        return spell(hand, slot, best.cx, best.cy, String.format(Locale.US, "punish: %d enemies clumped %s - %s", best.cluster, side(best.lane), hand[slot]));
    }

    Move attack(String[] hand, float elixir, List<Units.Unit> enemies, List<Units.Unit> mine, long now) {
        if (attackLane < 0) attackLane = weakerLane(enemies);
        int l = attackLane, slot;
        long sinceTank = tankT < 0 ? Long.MAX_VALUE : now - tankT;
        // 1. support the tank once it walks towards the bridge (3-10 s after it was placed)
        if (sinceTank > 3000 && sinceTank < 10000) {
            int tl = tankLane;
            if ((slot = slotWhere(hand, elixir, this::isRanged)) >= 0 && elixir >= cards.cost(hand[slot]) + 0.5f)
                return troop(hand, slot, laneX(tl), a.river + 0.55f * span, String.format(Locale.US, "attack %s: %s behind the %s", side(tl), hand[slot], "tank"));
            if (sinceTank > 6000 && (slot = slotWhere(hand, elixir, this::isMelee)) >= 0 && elixir >= 6)
                return troop(hand, slot, laneX(tl), a.river + 0.27f * span, String.format(Locale.US, "attack %s: %s joins the push", side(tl), hand[slot]));
        }
        // 2. big spell on the tower the push is hitting (or a free hit when elixir is full)
        if ((sinceTank > 9000 && sinceTank < 16000 || elixir >= 9.5f) && now - spellTowerT > 8000
                && (slot = slotOf(hand, BIG_SPELLS, elixir, false)) >= 0 && elixir >= cards.cost(hand[slot]) + 1) {
            int tl = tankLane >= 0 && sinceTank < 16000 ? tankLane : l;
            spellTowerT = now;
            return spell(hand, slot, laneX(tl), a.enemyTowerY, String.format(Locale.US, "attack %s: %s on the tower", side(tl), hand[slot]));
        }
        // 3. start a push: tank at the back of the lane (builds elixir while it walks); not in the first 20 s,
        //    when the opponent usually shows a push first
        if (elixir >= (now - startT < 20000 ? 9.5f : 8.5f) && sinceTank > 14000 && (slot = slotWhere(hand, elixir, this::isTank)) >= 0) {
            tankT = now; tankLane = l;
            return troop(hand, slot, laneX(l) + (a.cx - laneX(l)) * 0.3f, a.kingY, String.format(Locale.US, "attack %s: %s from the back", side(l), hand[slot]));
        }
        // 4. never waste elixir at the top: pressure at the bridge, or cycle a cheap card
        if (elixir >= 9.6f) {
            if ((slot = slotWhere(hand, elixir, this::isMelee)) >= 0)
                return troop(hand, slot, laneX(l), a.river + 0.27f * span, String.format(Locale.US, "pressure %s: %s at the bridge", side(l), hand[slot]));
            if ((slot = slotWhere(hand, elixir, c -> !isSpell(c))) >= 0)
                return troop(hand, slot, laneX(l) + (a.cx - laneX(l)) * 0.35f, a.kingY, String.format(Locale.US, "cycle: %s at the back (elixir full)", hand[slot]));
        }
        return null;
    }

    /** Lane with fewer enemy troops on their side (ties: the lane the enemy did not just attack). */
    int weakerLane(List<Units.Unit> enemies) {
        int[] n = new int[2];
        for (Units.Unit u : enemies) if (!ourSide(u)) n[lane(u.x)]++;
        if (n[0] != n[1]) return n[0] < n[1] ? 0 : 1;
        return lastEnemyLane == 0 ? 1 : 0;
    }

    static String side(int l) { return l == 0 ? "left" : "right"; }
}
