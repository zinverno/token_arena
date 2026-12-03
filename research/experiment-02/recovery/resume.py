"""One recorded continuation across a verified GET interruption. No retry of generation."""
import json
import os
from decimal import Decimal
from pathlib import Path
import sqlite3
import time
from unittest.mock import patch
import httpx
import series
from token_arena import live_recovery
from token_arena.providers import ProxyAPI
from token_arena.research import main_study
from token_arena.storage import Store,now
from token_arena.schema import digest

root=series.ROOT
saved=root/'private/checkpoints/first-financial-close'
key='P13-07/Gcrit/critic/0'
get=live_recovery.billing_get

def checked_get(provider,path):
    if path!='/proxyapi/balance' and not path.startswith('/proxyapi/requests/'):
        raise ValueError('Непредусмотренный финансовый адрес')
    for count,pause in enumerate((2,5,10,0),1):
        try:return get(provider,path)
        except httpx.TransportError as exc:
            with (root/'private'/'financial-get-errors.jsonl').open('a') as log:
                log.write(json.dumps(dict(utc=now(),method='GET',path=path,attempt=count,error=type(exc).__name__))+'\n')
            if not pause:raise
            time.sleep(pause)

def evidence(s):
    series.lock(s)
    manifest=series.load(saved/'SHA256SUMS.json')
    assert all(series.sha(saved/n)==v for n,v in manifest.items())
    assert manifest['registration.json']==series.sha(root/'registration.json')
    assert s.get('meta','physical_closed') and 'handshake' in s.get('meta','stop_reason','').lower()
    assert not s.get('meta','blind_closed') and not s.get('meta','vote_submission') and not s.all('intent')
    ballots=s.all('blind');assert len(ballots)==14 and all(not b['done'] for b in ballots)
    assert len(s.all('outcome'))==60 and len(s.ledger())==len(s.all('call'))==126
    assert all(r['status']=='settled' for r in s.ledger())
    assert s.get('late_finance',key)['verified_rub']=='0.285225'
    assert s.get('meta','active_lane')==key.rsplit('/',1)[0] and not s.get('answer',key.rsplit('/',1)[0])
    with sqlite3.connect(f'file:{saved}/closed.db?mode=ro&immutable=1',uri=True) as db:
        for t in ('docs','events','ledger'):
            sql='select * from '+t+' order by 1,2'
            assert [tuple(r) for r in s.db.execute(sql)]==db.execute(sql).fetchall()
    assert series.sha(root/'blind'/'ballots.html')==manifest['ballots.html']
    return manifest

def main():
    s=Store(series.DB)
    with s.worker():
        manifest=evidence(s);spent=sum(Decimal(r['actual']) for r in s.ledger());assert spent==Decimal('219.926395')
        b=checked_get(ProxyAPI(authorized=True),'/proxyapi/balance')
        available,used=series.key_funds(b,series.SERVER)
        assert abs(used-series.START_USED-spent)<=Decimal('1e-9') and available>=series.MAXIMUM-spent
        p=root/'recovery'/'registration.json'
        registration=dict(version='13.0/GET-1',utc=now(),protocol_sha256=series.sha(root/'RECOVERY_ADDENDUM.md'),script_sha256=series.sha(__file__),original_sha256=series.sha(root/'registration.json'),checkpoint_manifest=manifest,opening=b,previous_posts=126,previous_outcomes=60,spent=str(spent),budget=str(series.MAXIMUM),prior_ballot_digest=s.get('meta','ballot_digest'))
        if p.exists():raise ValueError('Уточнение уже зарегистрировано')
        series.write(p,registration)
        with s.atomic():
            s.put('meta','amendment_get_1',registration)
            s.put('meta','previous_close_get_1',dict(reason=s.get('meta','stop_reason'),digest=s.get('meta','ballot_digest')))
            s.db.execute("delete from docs where kind='meta' and id in ('stop_reason','ballot_digest')")
            s.put('meta','physical_closed',False);s.event('PHASE13_AMENDMENT_REGISTERED',registration=digest(registration))
        # A stale link must not invite the operator to submit the old batch.
        (root/'blind/ballots.html').write_text('<!doctype html><meta charset="utf-8"><title>Phase 13</title><p>Исследование продолжается. Полная анонимная очередь появится здесь после закрытия генерации.</p>')
        lane=key.rsplit('/',1)[0];t,cf,role=lane.split('/')
        e=series.Series(s,paid=False);c=e.challenge(t);draft=s.get('answer',t+'/S1/solver')
        old=s.ledger();response=e.respond(role,series.NAMES[series.MODEL[cf]],c,cf,series.extra(c,cf,draft))
        assert response['id']==lane and s.ledger()==old
        s.event('PHASE13_CACHED_NODE_RESTORED',source=key,new_generations=0);s.sync_log()
        print('Уточнение зарегистрировано. Узел восстановлен локально. Открывающий расход',spent,flush=True)
    s.db.close()
    with patch.object(main_study,'billing_get',checked_get),patch.object(live_recovery,'billing_get',checked_get),patch.object(series,'billing_get',checked_get):
        series.run()

if __name__=='__main__':main()
