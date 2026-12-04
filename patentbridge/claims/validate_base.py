"""Reference MVP validator, not a scientific or legal certification."""
import json, sys
from pathlib import Path
from jsonschema import Draft202012Validator
ROOT=Path(__file__).parent
SCHEMA=json.loads((ROOT/'schemas'/'scientific_schema.json').read_text(encoding='utf-8'))

def validate(data):
    errors=[f'{e.json_path}: {e.message}' for e in Draft202012Validator(SCHEMA).iter_errors(data)]
    if errors: return {'schema_errors':errors,'decisions':[]}
    groups=['sources','evidence','compounds','markush','syntheses','characterizations','assays','results','assertions']
    idx={g:{r['id']:r for r in data[g]} for g in groups}
    for g in groups:
        if len(idx[g])!=len(data[g]): errors.append(f'Duplicate IDs in {g}')
    def link(g,id,where):
        if id not in idx[g]: errors.append(f'{where}: unknown {g} ID {id}')
    for g in groups:
        for r in data[g]:
            for e in r.get('evidence_ids',[]): link('evidence',e,r['id'])
            if g=='evidence': link('sources',r['source_id'],r['id'])
            if g in ('syntheses','characterizations','results') or (g=='assertions' and r['compound_id'] is not None): link('compounds',r['compound_id'],r['id'])
            if g=='results': link('assays',r['assay_id'],r['id'])
            if g=='markush':
                for c in r['covered_compound_ids']: link('compounds',c,r['id'])
    for gap in data['gaps']: link('assertions',gap['assertion_id'],'gap')
    if errors: return {'schema_errors':errors,'decisions':[]}
    decisions=[]
    for a in data['assertions']:
        issues=[]
        def add(dec,code,field,question): issues.append(dict(decision=dec,code=code,field=field,question=question))
        def required(v,field):
            if v is None or v=='' or v==[]: add('BLOCK','MISSING',field,f'Provide {field}.')
        def evidence(ids):
            required(ids,'evidence_ids')
            for eid in ids:
                e=idx['evidence'][eid]; src=idx['sources'][e['source_id']]
                if data['dataset_kind']=='REAL' and src['role']!='PROJECT_DATA': add('BLOCK','NONPROJECT_SOURCE',eid,'Provide project evidence.')
                if e['readability']=='FAIL': add('BLOCK','UNREADABLE',eid,'Provide readable evidence.')
                elif e['readability']=='UNKNOWN' or e['verification']!='VERIFIED': add('REVIEW','UNVERIFIED',eid,'Verify against original source.')
        evidence(a['evidence_ids'])
        if a['semantic_support']=='FAIL': add('BLOCK','UNSUPPORTED','text','Revise assertion to match evidence.')
        elif a['semantic_support']=='UNKNOWN': add('REVIEW','SEMANTIC_UNKNOWN','text','Check whether evidence supports assertion.')
        c=idx['compounds'].get(a['compound_id'])
        if a['type']!='FAMILY_ACTIVITY':
            required(c,'compound_id')
            if c:
                required(c['smiles'],'smiles'); evidence(c['evidence_ids'])
                if c['identity']!='CONFIRMED': add('REVIEW','IDENTITY','compound_id','Confirm chemical identity.')
        if a['type']=='NUMERIC_ACTIVITY':
            r=idx['results'].get(a['record_id']); required(r,'result')
            if r:
                assay=idx['assays'][r['assay_id']]; evidence(r['evidence_ids']); evidence(assay['evidence_ids'])
                for f in ('value','unit','relation'): required(r[f],f)
                required(assay['model'],'assay.model'); required(assay['procedure'],'assay.procedure')
                if r['availability']!='PRESENT': add('BLOCK','NO_RESULT','availability','Provide actual measured result.')
                if r['compound_id']!=a['compound_id'] or r['endpoint']!=assay['endpoint']: add('BLOCK','LINK_MISMATCH','record_id','Correct the result linkage.')
                if r['endpoint'] in ('IC50','EC50','Ki','Kd') and r['unit'] not in ('M','mM','uM','µM','μM','nM','pM',None): add('BLOCK','UNIT','unit','Confirm concentration unit.')
                if not r['evidence_ids'] or any(idx['evidence'][e]['kind']!='EXPERIMENTAL' for e in r['evidence_ids']): add('BLOCK','NOT_EXPERIMENTAL','evidence_ids','Provide experimental evidence.')
                if assay['replicates'] is None: add('WARN','REPLICATES','replicates','Provide number and type of repeats.')
                scale={'M':1e9,'mM':1e6,'uM':1e3,'µM':1e3,'μM':1e3,'nM':1,'pM':.001}
                for other in data['results']:
                    if other['id']==r['id'] or r['measurement_id'] is None or other['measurement_id']!=r['measurement_id']: continue
                    if (other['compound_id'],other['assay_id'],other['endpoint'])!=(r['compound_id'],r['assay_id'],r['endpoint']): add('REVIEW','CONTEXT_CONFLICT','measurement_id','Verify measurement identity.'); continue
                    if None not in (other['value'],r['value']) and other['unit'] in scale and r['unit'] in scale:
                        import math
                        if not math.isclose(other['value']*scale[other['unit']],r['value']*scale[r['unit']],rel_tol=1e-9) or other['relation']!=r['relation']: add('REVIEW','CONFLICT','measurement_id','Reconcile reported values for the same measurement.')
        elif a['type'] in ('YIELD','SYNTHESIS_PERFORMED'):
            r=idx['syntheses'].get(a['record_id']); required(r,'synthesis')
            if r:
                evidence(r['evidence_ids']); required(r['procedure'],'procedure')
                if r['compound_id']!=a['compound_id'] or r['execution']!='PERFORMED' or not r['evidence_ids'] or any(idx['evidence'][e]['kind']!='EXPERIMENTAL' for e in r['evidence_ids']): add('BLOCK','NO_EXECUTED_SYNTHESIS','synthesis','Confirm performed synthesis and compound linkage.')
                if a['type']=='YIELD': required(r['yield_percent'],'yield_percent')
        elif a['type']=='FAMILY_ACTIVITY':
            required(idx['markush'].get(a['record_id']),'markush'); add('REVIEW','GENERALIZATION','markush','Expert review of scope and support required.')
        decision=next((d for d in ('BLOCK','REVIEW','WARN') if any(i['decision']==d for i in issues)),'ALLOW')
        decisions.append({'assertion_id':a['id'],'decision':decision,'issues':issues})
    return {'schema_errors':[],'decisions':decisions}

if __name__=='__main__':
    print(json.dumps(validate(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))),ensure_ascii=False,indent=2))
