"""Build step 6b: derive the adult red-trigger set from the rule files.

Reads research/E/build_order.md step 6 ("Switch on"), research/A/rules_A.yaml
and research/E/rules_E.yaml, and writes strength_app/red_triggers_data.py.
Do not hand-edit that file; re-run this script:

    python scripts/derive_red_triggers.py <workspace>/research

Kept: ids on the step 6 switch-on line that exist in a rule file with
app_action_enabled true, an adult or all-ages scope, and a red action
(rules_A safety_class red_flag; rules_E action "red stop and refer").
Dropped, by rule text: E-O1 / E-O2 (routers, used for routing), A s4_01
(step 7, round5_review #1), A s5_25 (escalate rule, round5_review #1),
youth-only ids (round5_review #2). The standard library only: no yaml module.
"""
import os
import re
import sys

ROUTERS = {'E-O1', 'E-O2'}
MOVED = {'s4_01': 'step 7 (round5_review #1)', 's5_25': 'escalate text rule (round5_review #1)'}


def expand(token):
    """'E-RF1-E-RF5' or 's4_01-s4_06' -> list of ids."""
    m = re.fullmatch(r'([A-Za-z-]*?[A-Za-z]-?)(\d+)-\1(\d+)', token)
    if m:
        return [f'{m.group(1)}{i}' for i in range(int(m.group(2)), int(m.group(3)) + 1)]
    m = re.fullmatch(r'(s\d+_)(\d+)-s\d+_(\d+)', token)
    if m:
        w = len(m.group(2))
        return [f'{m.group(1)}{str(i).zfill(w)}' for i in range(int(m.group(2)), int(m.group(3)) + 1)]
    return [token]


def switch_on(build_order, n=6):
    text = open(build_order, encoding='utf-8').read()
    step = text.split(f'{n}. **', 1)[1].split(f'\n{n + 1}. **', 1)[0]
    line = next(l for l in step.split('\n') if 'Switch on:' in l)
    line = line.split('Switch on:', 1)[1].replace(' where their triggers match', '').rstrip('. ')
    ids = []
    for part in re.split(r',\s*|\s+and\s+', line):
        part = re.sub(r'^(and\s+)?(frozen\s+)?(A\s+)?', '', part.strip())
        if part:
            ids += expand(part)
    return ids


def blocks(path, start):
    text = open(path, encoding='utf-8').read()
    out = {}
    for chunk in re.split(start, text)[1:]:
        rid = chunk.split('\n', 1)[0].strip()
        out[rid] = chunk
    return out


def field(chunk, name):
    m = re.search(r'^\s*' + name + r':\s*(.+)$', chunk, re.M)
    return m.group(1).strip().strip('"') if m else ''


def derive(research):
    a = blocks(os.path.join(research, 'A', 'rules_A.yaml'), r'\n- rule_id: ')
    e = blocks(os.path.join(research, 'E', 'rules_E.yaml'), r'\n  - id: ')
    kept, dropped = [], {}
    for rid in switch_on(os.path.join(research, 'E', 'build_order.md')):
        if rid in ROUTERS:
            dropped[rid] = 'router (E-O1/E-O2 route every trigger)'
            continue
        if rid in MOVED:
            dropped[rid] = MOVED[rid]
            continue
        if rid in a:
            c = a[rid]
            age = field(c, 'age_scope')
            red = field(c, 'safety_class') == 'red_flag'
            urgency = field(c, 'urgency')
            inputs = re.findall(r'- name: (.+)\n\s+collection_method: (.+)', c)
            src = 'A'
        elif rid in e:
            c = e[rid]
            age = field(c, 'age_scope')
            red = field(c, 'action').startswith('red stop and refer')
            urgency = 'set no urgency' if 'set no urgency' in field(c, 'action') else 'not specified'
            inputs = [('athlete report', 'self-report')]
            src = 'E'
        else:
            dropped[rid] = 'not in a rule file'
            continue
        if field(c, 'app_action_enabled') != 'true':
            dropped[rid] = 'app_action_enabled false'
        elif age not in ('adult_18_plus', 'all ages'):
            dropped[rid] = 'youth only (under-18 launch)'
        elif not red:
            dropped[rid] = 'not a red action'
        else:
            kept.append({'rule_id': rid, 'file': src, 'age_scope': age, 'urgency': urgency,
                         'inputs': [{'name': n.strip(), 'method': m.strip()} for n, m in inputs]})
    return kept, dropped


def router(c, src):
    """The E-O router from the rule's own fields: rules_E 'keep hold until
    seen' -> E-O7 (hold open); rules_A then 'escalate' -> E-O1 (not healthy);
    any other red action -> E-O2 (red flag)."""
    if src == 'E':
        return 'E-O7' if 'keep hold until seen' in field(c, 'action') else 'E-O2'
    return 'E-O1' if field(c, 'then') == 'escalate' else 'E-O2'


def derive_heart(research):
    """Step 7: build_order step 7 'Switch on', enabled, adult or all ages
    (a scope naming adults counts), red action. Youth-only ids drop."""
    a = blocks(os.path.join(research, 'A', 'rules_A.yaml'), r'\n- rule_id: ')
    e = blocks(os.path.join(research, 'E', 'rules_E.yaml'), r'\n  - id: ')
    kept, dropped = [], {}
    for rid in switch_on(os.path.join(research, 'E', 'build_order.md'), 7):
        src = 'A' if rid in a else 'E' if rid in e else None
        if src is None:
            dropped[rid] = 'not in a rule file'
            continue
        c = (a if src == 'A' else e)[rid]
        age = field(c, 'age_scope')
        if src == 'A':
            red = field(c, 'safety_class') == 'red_flag'
            urgency = field(c, 'urgency')
            inputs = [{'name': n.strip(), 'method': m.strip()} for n, m in
                      re.findall(r'- name: (.+)\n\s+collection_method: (.+)', c)]
        else:
            red = field(c, 'action').startswith('red stop and refer')
            urgency = 'not specified'
            inputs = [{'name': 'athlete report', 'method': 'self-report'}]
        if field(c, 'app_action_enabled') != 'true':
            dropped[rid] = 'app_action_enabled false'
        elif not (age == 'all ages' or 'adult' in age):
            dropped[rid] = 'youth only (under-18 launch)'
        elif not red:
            dropped[rid] = 'not a red action'
        else:
            kept.append({'rule_id': rid, 'file': src, 'age_scope': age, 'urgency': urgency,
                         'router': router(c, src), 'inputs': inputs})
    return kept, dropped


def main(research):
    kept, dropped = derive(research)
    heart, heart_dropped = derive_heart(research)
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, '..', 'strength_app', 'red_triggers_data.py')
    body = ('"""GENERATED by scripts/derive_red_triggers.py from research/E/build_order.md\n'
            'step 6, research/A/rules_A.yaml and research/E/rules_E.yaml. Do not edit."""\n\n'
            f'TRIGGERS = {kept!r}\n\nDROPPED = {dropped!r}\n\n'
            f'# Step 7 (build_order step 7)\nHEART_TRIGGERS = {heart!r}\n\nHEART_DROPPED = {heart_dropped!r}\n')
    open(out, 'w', encoding='utf-8', newline='\n').write(body)
    print(len(kept), [t['rule_id'] for t in kept])
    print(dropped)
    print(len(heart), [(t['rule_id'], t['router'], t['urgency']) for t in heart])
    print(heart_dropped)


if __name__ == '__main__':
    main(sys.argv[1])
