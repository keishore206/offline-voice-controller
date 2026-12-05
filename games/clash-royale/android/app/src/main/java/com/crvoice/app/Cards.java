package com.crvoice.app;

import android.content.Context;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Card database (port of cards.py): name -> cost, type (T troop, B building, S spell, A anywhere), aliases. */
public final class Cards {
    public static final class Card {
        public final String name, type;
        public final int cost;
        public final List<String> aliases;

        Card(String name, int cost, String type, List<String> aliases) {
            this.name = name; this.cost = cost; this.type = type; this.aliases = aliases;
        }
    }

    public final LinkedHashMap<String, Card> map = new LinkedHashMap<>();
    public final LinkedHashMap<String, Integer> slots = new LinkedHashMap<>();
    private List<String[]> phrases;

    public static String readAsset(Context c, String name) throws Exception {
        try (InputStream in = c.getAssets().open(name)) {
            java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
            byte[] b = new byte[8192];
            for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    public static Cards load(Context c) throws Exception { return fromJson(readAsset(c, "cards.json")); }

    public static Cards fromJson(String json) throws Exception {
        Cards db = new Cards();
        JSONObject o = new JSONObject(json);
        JSONArray arr = o.getJSONArray("cards");
        for (int i = 0; i < arr.length(); i++) {
            JSONArray e = arr.getJSONArray(i);
            List<String> al = new ArrayList<>();
            JSONArray a = e.getJSONArray(3);
            for (int k = 0; k < a.length(); k++) al.add(a.getString(k));
            db.map.put(e.getString(0), new Card(e.getString(0), e.getInt(1), e.getString(2), al));
        }
        // JSONObject does not keep order: rebuild in the order of cards.py SLOT_PHRASES values
        JSONObject s = o.getJSONObject("slots");
        List<String> keys = new ArrayList<>();
        for (java.util.Iterator<String> it = s.keys(); it.hasNext(); ) keys.add(it.next());
        keys.sort((x, y) -> s.optInt(x) != s.optInt(y) ? s.optInt(x) - s.optInt(y) : x.compareTo(y));
        for (String k : keys) db.slots.put(k, s.getInt(k));
        return db;
    }

    public int cost(String name) { Card c = map.get(name); return c == null ? 0 : c.cost; }

    public String type(String name) { Card c = map.get(name); return c == null ? "T" : c.type; }

    public boolean canGoAnywhere(String name) { String t = type(name); return t.equals("S") || t.equals("A"); }

    /** [(spoken phrase, card)] longest first, incl. plural/singular variants. */
    public synchronized List<String[]> allPhrases() {
        if (phrases != null) return phrases;
        List<String[]> out = new ArrayList<>();
        Map<String, String> owner = new HashMap<>();
        for (Card c : map.values()) {
            List<String> ps = new ArrayList<>();
            ps.add(c.name);
            ps.addAll(c.aliases);
            for (String p : ps) if (!owner.containsKey(p)) { owner.put(p, c.name); out.add(new String[]{p, c.name}); }
        }
        for (String[] pc : new ArrayList<>(out)) {
            String p = pc[0];
            String v = p.endsWith("s") ? p.substring(0, p.length() - 1) : p + "s";
            if (v.length() > 2 && !owner.containsKey(v)) { owner.put(v, pc[1]); out.add(new String[]{v, pc[1]}); }
        }
        out.sort((a, b) -> b[0].length() - a[0].length());   // List.sort is stable, like Python's sort
        return phrases = out;
    }

    /** Words for the speech grammar: phrases of the deck cards. */
    public List<String> deckWords(Collection<String> deck) {
        List<String> w = new ArrayList<>();
        for (String[] pc : allPhrases()) if (deck.contains(pc[1])) for (String x : pc[0].split(" ")) if (!w.contains(x)) w.add(x);
        return w;
    }
}
