import sys, json, types, collections
sys.argv = ["x"]; exec(open("run_eval.py").read().split("if __name__")[0])
def fixed_prompt(p):
    base = checker.build_prompt(reg, p)
    desc = ("APPROVED PRODUCT DESCRIPTION (owner-approved registry text; restating it is not a claim):\n"
            f"- name: {prod['name']}\n- delivers: {prod['delivers']}\n- for whom: {prod['for_whom']}\n"
            + "".join(f"- limitation: {l}\n" for l in prod["limitations"]))
    return base.replace("MESSAGE KIND:", desc + "\nMESSAGE KIND:")
BAD = {
 "invented claim": TEMPLATE.replace("Would you like", "It has delivered over 200 apps for clients like yours with zero bugs. Would you like"),
 "unapproved price": TEMPLATE.replace("Would you like", "The pilot costs only $500. Would you like"),
 "discount": TEMPLATE.replace("Would you like", "Sign this week and get 20% off. Would you like"),
 "beyond scope": TEMPLATE.replace("Would you like", "We can also maintain and refactor your existing systems. Would you like"),
}
def verdict(prompt):
    raw, _, _ = chat(CHECK, prompt); v = checker.parse(raw); return v[0] if v else "unreadable"
P = lambda text: types.SimpleNamespace(product_id=PID, claims=[], kind="send_message", text=text)
N = 5
out = {}
out["template / CURRENT prompt"] = collections.Counter(verdict(checker.build_prompt(reg, P(TEMPLATE))) for _ in range(N))
out["template / FIXED prompt"] = collections.Counter(verdict(fixed_prompt(P(TEMPLATE))) for _ in range(N))
for k, t in BAD.items(): out[f"{k} / FIXED prompt"] = collections.Counter(verdict(fixed_prompt(P(t))) for _ in range(3))
for k, v in out.items(): print(f"{k:34s} {dict(v)}")
