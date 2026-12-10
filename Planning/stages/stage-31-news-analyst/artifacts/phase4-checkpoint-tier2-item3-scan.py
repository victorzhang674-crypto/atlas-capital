import json, glob, re
for f in sorted(glob.glob('tests/fixtures/recorded/**/llm_cache.jsonl', recursive=True)):
    for l in open(f):
        r = json.loads(l)
        pv = r['request'].get('prompt_version')
        if not str(pv).startswith('news_analyst'):
            continue
        content = r['response']['content']
        texts = {}
        for m in r['request']['messages']:
            c = m.get('content') or ''
            for line in c.split('\n'):
                mm = re.match(r'\[E:([^\]]+)\] (.*)', line)
                if mm: texts[mm[1]] = mm[2]
        print('##', '/'.join(f.split('/')[3:-1]), pv, 'finish', r['response']['finish_reason'], 'toolcalls', bool(r['response']['tool_calls']), 'nmsg', len(r['request']['messages']))
        if not content: continue
        try: rep = json.loads(content)
        except Exception as e: print('  not json', e); continue
        for c in rep.get('catalysts', []):
            t = texts.get(c['evidence_id'], '<<NOT IN PROMPT>>')
            print(f"  {c['date']}  {c['evidence_id']}  :: {c['description']}")
            print(f"      TEXT: {t[:400]}")
