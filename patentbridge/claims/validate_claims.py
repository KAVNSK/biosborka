"""Sidecar validator; checks supplied attestations, not chemistry, source text or patentability."""
import json, sys
from pathlib import Path
from jsonschema import Draft202012Validator
from .validate_base import validate as validate_base
ROOT=Path(__file__).parent
SCHEMA=json.loads((ROOT/'schemas'/'claim_schema.json').read_text(encoding='utf-8'))
PRIORITY=('BLOCK','REVIEW','WARN','ALLOW')
def validate(base, doc):
    b=validate_base(base)
    errors=b['schema_errors']+[f'{e.json_path}: {e.message}' for e in Draft202012Validator(SCHEMA).iter_errors(doc)]
    if errors:return {'errors':errors,'decisions':[]}
    if base['project_id']!=doc['project_id']:return {'errors':['Project mismatch'],'decisions':[]}
    groups={k:{r['id']:r for r in base[k]} for k in ('evidence','sources','markush','compounds','assertions','syntheses')}
    for k in ('claims','claim_features','scope_extensions'):
        groups[k]={r['id']:r for r in doc[k]}
        if len(groups[k])!=len(doc[k]):errors.append('Duplicate '+k)
    models={m['markush_id']:m for m in doc['models']}
    if len(models)!=len(doc['models']):errors.append('Duplicate models')
    if sorted(c['number'] for c in doc['claims'])!=list(range(1,len(doc['claims'])+1)):errors.append('Nonconsecutive claim numbering')
    if errors:return {'errors':errors,'decisions':[]}
    results={}; domains={}; multi_ancestry={}; assertions={x['assertion_id']:x for x in b['decisions']}
    for c in sorted(doc['claims'],key=lambda x:x['number']):
        issues=[]
        def add(d,r,msg):issues.append({'decision':d,'rule':r,'message':msg})
        def ev(ids,rule,required=True):
            if required and not ids:add('REVIEW',rule,'Missing evidence links')
            for i in ids:
                e=groups['evidence'].get(i)
                if not e:add('BLOCK',rule,'Unknown evidence '+i);continue
                if base['dataset_kind']=='REAL' and groups['sources'][e['source_id']]['role']!='PROJECT_DATA':add('BLOCK',rule,'Nonproject evidence cannot establish project disclosure or measurement')
                if e['readability']=='FAIL':add('BLOCK',rule,'Unreadable evidence '+i)
                elif e['readability']!='PASS' or e['verification']!='VERIFIED':add('REVIEW',rule,'Unverified evidence '+i)
        def status(v,r,allow_na=False):
            if v=='FAIL':add('BLOCK',r,'Check failed')
            elif v=='UNKNOWN' or (v=='N/A' and not allow_na):add('REVIEW',r,'Check not established')
        parents=[]
        expected_mode=('NONE' if not c['parent_ids'] else 'SINGLE' if len(c['parent_ids'])==1 else 'ALTERNATIVE')
        if c.get('dependency_mode',expected_mode)!=expected_mode:add('BLOCK','RU-01','Dependencies must be alternative, not cumulative')
        for pid in c['parent_ids']:
            if pid not in results:add('BLOCK','CV-01','Missing or forward parent '+pid)
            else:
                parents.append(groups['claims'][pid])
                if results[pid]['decision']!='ALLOW':add(results[pid]['decision'],'CV-01','Parent issue '+pid)
        nested=any(multi_ancestry.get(x['id'],False) for x in parents)
        multi_ancestry[c['id']]=len(c['parent_ids'])>1 or nested
        if len(parents)>1 and nested:add('REVIEW','RU-02','Nested multiple dependency: check exception under para 67 and 62(3)')
        for rid in c.get('reference_claim_ids',[]):
            if rid not in results:add('BLOCK','RU-03','Missing or forward cross-object reference '+rid)
            else:
                if results[rid]['decision']!='ALLOW':add(results[rid]['decision'],'RU-03','Referenced claim issue '+rid)
                status(c.get('legal_form_check','UNKNOWN'),'RU-03')
        if c.get('legal_form_check','UNKNOWN')=='FAIL':add('BLOCK','RU-03','Invalid legal wording')
        if len([x for x in doc['claims'] if not x['parent_ids']])>1 and not c['parent_ids']:status(c.get('unity_check','UNKNOWN'),'RU-04')
        structural=c['type'].startswith('COMPOUND_'); mid=c['markush_id']; m=groups['markush'].get(mid); model=models.get(mid)
        standalone = structural and c['type']=='COMPOUND_SPECIFIC' and mid is None and not c['parent_ids']
        if structural:
            if standalone:
                # A confirmed individual structure may be disclosed independently
                # of a Markush family. It must not be silently attached to one.
                for k,r in [('formula_check','CV-05'),('constraint_check','CV-05'),('subset_check','CV-05'),('nonempty_check','CV-05')]:status(c[k],r)
                if c.get('restrictions'):
                    add('BLOCK','CV-05','Standalone individual structure cannot carry Markush variable restrictions')
                if len(c['compound_ids'])!=1:
                    add('BLOCK','CV-05','Standalone structure claim must identify exactly one compound')
                for cid in c['compound_ids']:
                    co=groups['compounds'].get(cid)
                    if not co:add('BLOCK','CV-05','Unknown compound')
                    else:
                        if co['identity']!='CONFIRMED':add('REVIEW','CV-05','Unconfirmed individual structure')
                        ev(co.get('evidence_ids') or [],'CV-05')
            else:
                if not m:add('BLOCK','CV-02','Missing Markush')
                elif m['approval']!='APPROVED':add('REVIEW','CV-02','Markush not approved')
                if m:ev(m['evidence_ids'],'CV-02')
                for k,r in [('formula_check','CV-02'),('constraint_check','CV-03'),('nonempty_check','CV-04')]:status(c[k],r)
                if any(q['markush_id']!=mid or not q['type'].startswith('COMPOUND_') for q in parents):add('REVIEW','CV-04','Different Markush or category needs external comparison')
                if c['type']=='COMPOUND_SUBGENUS' and not c['parent_ids']:add('BLOCK','CV-01','Subgenus needs parent in MVP')
                if model:ev(model['evidence_ids'],'CV-03')
                finite=bool(model and model['mode']=='FINITE_INDEPENDENT' and model['variables'] and len(parents)==len(c['parent_ids']) and all(q['id'] in domains and q['markush_id']==mid for q in parents))
                simple=all(r['operation'] in ('RESTRICT_VARIABLE','FIX_VARIABLE') for r in c['restrictions'])
                if finite and simple:
                    branches=[branch for q in parents for branch in domains[q['id']]] if parents else [model['variables']]
                    if len(branches)>256:add('REVIEW','CV-04','Branch limit exceeded; external comparison required')
                    else:
                        next_branches=[]
                        for branch in branches:
                            domain={k:set(v) for k,v in branch.items()};old={k:set(v) for k,v in domain.items()}
                            for r in c['restrictions']:
                                k=r['variable'];v=set(r['allowed_values']);op=r['operation']
                                if k not in domain or not v or (op=='FIX_VARIABLE' and len(v)!=1):add('BLOCK','CV-04','Invalid restriction');continue
                                if not v<=domain[k]:add('BLOCK','CV-04','New or previously excluded value on a parent branch')
                                domain[k]&=v
                                if not domain[k]:add('BLOCK','CV-04','Empty domain')
                            if parents and domain==old and c['type']!='COMPOUND_SPECIFIC':add('BLOCK','CV-04','No additional restriction on a parent branch')
                            next_branches.append(domain)
                        if c['type']!='COMPOUND_SPECIFIC':domains[c['id']]=next_branches
                elif parents or c['restrictions']:status(c['subset_check'],'CV-04')
                if c['type']=='COMPOUND_SPECIFIC' and not c['compound_ids']:add('BLOCK','CV-05','Missing individual compounds')
                for cid in c['compound_ids']:
                    co=groups['compounds'].get(cid)
                    if not co:add('BLOCK','CV-05','Unknown compound')
                    elif co['identity']!='CONFIRMED':add('REVIEW','CV-05','Unconfirmed identity')
                    if m and cid not in m['covered_compound_ids']:add('REVIEW','CV-05','Membership not established')
                    if parents or c['restrictions']:status(c['subset_check'],'CV-05')
                for x in doc['scope_extensions']:
                    if x['markush_id']==mid:
                        ev(x['evidence_ids'],'CV-09');status(x['review'],'CV-09')
                        if x['support'] in ('INFERRED','UNSUPPORTED') and x['review']!='PASS':add('REVIEW','CV-09','Extension needs expert review')
        if parents and not structural:status(c['subset_check'],'CV-04')
        for k in ('text_check','cross_section_check'):status(c[k],'CV-10')
        ev(c['external_check_evidence_ids'],'CV-10')
        if not c['feature_ids']:add('REVIEW','CV-06','No mapped features')
        mapped=[]
        for fid in c['feature_ids']:
            f=groups['claim_features'].get(fid)
            if not f or f['claim_id']!=c['id']:add('BLOCK','CV-06','Invalid feature link');continue
            mapped.append(f['type']);ev(f['evidence_ids'],'CV-06');status(f['disclosure_check'],'CV-06');status(f['semantic_check'],'CV-08');status(f['scope_review'],'CV-09',True)
            if f['type']=='THERAPEUTIC_PROPOSAL':
                med=f.get('medical_disclosure_evidence_ids',[])
                if not med:add('REVIEW','RU-05','Medical use not explicitly disclosed; advisory only')
                else:
                    ev(med,'RU-05')
                    status(f.get('medical_disclosure_check','UNKNOWN'),'RU-05')
                if f['scope_review']!='PASS':add('REVIEW','CV-07','Therapeutic proposal needs expert review')
                if not f.get('reviewer'):add('REVIEW','RU-05','Missing reviewer identity')
            if f['type']=='PROCESS':
                ids=f.get('synthesis_ids',[])
                if not ids:add('REVIEW','RU-06','No linked synthesis procedure')
                for sid in ids:
                    sy=groups['syntheses'].get(sid)
                    if not sy:add('BLOCK','RU-06','Unknown synthesis '+sid);continue
                    ev(sy['evidence_ids'],'RU-06')
                    if not sy['procedure']:add('BLOCK','RU-06','Missing procedure')
                    if sy['execution']!='PERFORMED':add('REVIEW','RU-06','Proposed procedure, not executed')
                status(c.get('legal_form_check','UNKNOWN'),'RU-06')
            if f['type']=='BIOLOGICAL_FACT' and not f['assertion_ids']:add('BLOCK','CV-07','No biological assertion')
            for aid in f['assertion_ids']:
                a=assertions.get(aid)
                if not a:add('BLOCK','CV-07','Unknown assertion')
                elif a['decision']!='ALLOW':add(a['decision'],'CV-07','Point 3 assertion '+aid)
        needed={'COMPOUND_GENUS':'STRUCTURE','COMPOUND_SUBGENUS':'STRUCTURE','COMPOUND_SPECIFIC':'STRUCTURE','COMPOSITION':'COMPOSITION','BIOLOGICAL_USE':'BIOLOGICAL_FACT','THERAPEUTIC_USE':'THERAPEUTIC_PROPOSAL','PROCESS':'PROCESS'}[c['type']]
        if needed not in mapped:add('REVIEW','CV-06','Missing required feature category')
        if c['type']=='THERAPEUTIC_USE':status(c.get('legal_form_check','UNKNOWN'),'RU-05')
        decision=next(d for d in PRIORITY if d=='ALLOW' or any(i['decision']==d for i in issues))
        results[c['id']]={'claim_id':c['id'],'decision':decision,'issues':issues}
    return {'errors':[],'decisions':list(results.values()),'draft_claim_ids':[i for i,r in results.items() if r['decision'] in ('ALLOW','WARN')], 'review_report':[r for r in results.values() if r['decision']!='ALLOW']}
if __name__=='__main__':print(json.dumps(validate(*[json.loads(Path(x).read_text(encoding='utf-8')) for x in sys.argv[1:3]]),ensure_ascii=False,indent=2))
