"""Conservative release gate. Attestations are inputs, not computed legal findings.
Trusted reviewers must come from application authentication, not LLM output.
"""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
from .validate_claims import validate as validate_claims
RULES=json.loads((ROOT/'schemas'/'regulatory_rules_ru.json').read_text(encoding='utf-8'))['rules']
PRIORITY=['BLOCK','REVIEW','WARN','ALLOW']
def digest(base,claims,document):
    # The snapshot binds the source disclosure, claim wording, structure links,
    # evidence links and document text, but deliberately excludes reviewer
    # decisions so a signed review can be applied without changing the object
    # that was reviewed.
    import copy
    stable = copy.deepcopy(claims)
    claim_fields = ('formula_check','constraint_check','subset_check','nonempty_check','cross_section_check','text_check','legal_form_check','unity_check')
    feature_fields = ('disclosure_check','semantic_check','scope_review','medical_disclosure_check')
    for claim in stable.get('claims',[]):
        for field in claim_fields:
            if field in claim:
                claim[field] = 'UNKNOWN'
    for feature in stable.get('claim_features',[]):
        for field in feature_fields:
            if field in feature:
                feature[field] = 'UNKNOWN'
        if 'reviewer' in feature:
            feature['reviewer'] = None
    return hashlib.sha256(json.dumps([base,stable,document],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def evaluate(base,claims,document,attestations,trusted_reviewers=()):
    initial=validate_claims(base,claims)
    if initial['errors']:return {'errors':initial['errors'],'claims':[],'export_ready':False,'review_report':[]}
    h=digest(base,claims,document); trusted=set(trusted_reviewers)
    records={}; errors=[]; expected_targets={'DOCUMENT'}|{c['id'] for c in claims['claims']}; rule_ids={r['id'] for r in RULES}
    ev={e['id']:e for e in base['evidence']}; sources={s['id']:s for s in base['sources']}
    for a in attestations:
        if not isinstance(a,dict):errors.append('Invalid attestation');continue
        key=(a.get('target_id'),a.get('rule_id'))
        if key[0] not in expected_targets or key[1] not in rule_ids or key in records or a.get('status') not in ('PASS','FAIL','UNKNOWN','N/A'):errors.append('Invalid or duplicate attestation '+str(key));continue
        records[key]=a
    if errors:return {'errors':errors,'claims':[],'export_ready':False,'review_report':[]}
    def check(r,target):
        a=records.get((target,r['id']),{}); s=a.get('status','UNKNOWN'); reason=''
        if a.get('snapshot_sha256')!=h or a.get('reviewer') not in trusted or not a.get('rationale'):s='UNKNOWN';reason='Missing, stale or untrusted attestation'
        # A claim-level PASS must be traceable to project evidence. This does not establish semantic adequacy.
        ids=a.get('evidence_ids',[])
        if not isinstance(ids,list) or any(not isinstance(i,str) or i not in ev for i in ids):return {'target_id':target,'rule_id':r['id'],'decision':'BLOCK','reason':'Invalid evidence reference'}
        if target!='DOCUMENT' and s=='PASS' and (not ids or any(ev[i]['verification']!='VERIFIED' or ev[i]['readability']!='PASS' or (base['dataset_kind']=='REAL' and sources[ev[i]['source_id']]['role']!='PROJECT_DATA') for i in ids)):s='UNKNOWN';reason='Verified project evidence not established'
        # N/A accepted only for explicitly conditional requirements, with trusted rationale.
        if s=='N/A' and r['id'] not in ('NR12','NR21'):s='UNKNOWN';reason='Mandatory applicable check cannot be waived'
        decision='ALLOW' if s in ('PASS','N/A') else 'BLOCK' if s=='FAIL' else 'REVIEW'
        return {'target_id':target,'rule_id':r['id'],'decision':decision,'reason':reason or a.get('rationale','No attestation')}
    def worst(ds):return min(ds,key=PRIORITY.index) if ds else 'ALLOW'
    out=[]; byid={}; report=[]; initial_map={x['claim_id']:x for x in initial['decisions']}; independent=sum(not c['parent_ids'] for c in claims['claims'])
    for c in sorted(claims['claims'],key=lambda x:x['number']):
        applicable={'ALL',c['type'],'RANGE_OR_KNOWN_FORM'}
        if c['type'].startswith('COMPOUND_'):applicable.add('BIOACTIVE_COMPOUND')
        if independent>1 and not c['parent_ids']:applicable.add('MULTI_INDEPENDENT')
        checks=[check(r,c['id']) for r in RULES if r['scope']=='CLAIM' and applicable.intersection(r['targets'])]
        for pid in c['parent_ids']+c.get('reference_claim_ids',[]):
            if pid in byid and byid[pid] in ('BLOCK','REVIEW'):checks.append({'target_id':c['id'],'rule_id':'RELEASE_DEPENDENCY','decision':byid[pid],'reason':'Parent/reference not released'})
        d=worst([initial_map[c['id']]['decision']]+[x['decision'] for x in checks]);byid[c['id']]=d
        out.append({'claim_id':c['id'],'number':c['number'],'decision':d,'base_issues':initial_map[c['id']]['issues'],'regulatory_checks':checks})
        report.extend(x for x in checks if x['decision']!='ALLOW')
    docchecks=[check(r,'DOCUMENT') for r in RULES if r['scope']=='DOCUMENT' and r['method']=='ATTESTATION']
    abstract=document.get('abstract')
    if not isinstance(abstract,str) or not abstract.strip():docchecks.append({'target_id':'DOCUMENT','rule_id':'NR19','decision':'REVIEW','reason':'Abstract absent'})
    elif len(abstract)>1000:docchecks.append({'target_id':'DOCUMENT','rule_id':'NR20','decision':'WARN','reason':'Recommended length exceeded'})
    if not out:docchecks.append({'target_id':'DOCUMENT','rule_id':'NR17','decision':'REVIEW','reason':'No claims'})
    kept=[x for x in out if x['decision'] in ('ALLOW','WARN')]
    if [x['number'] for x in kept]!=list(range(1,len(kept)+1)):docchecks.append({'target_id':'DOCUMENT','rule_id':'EXPORT_NUMBERING','decision':'REVIEW','reason':'Renumber and regenerate references, revalidate new snapshot before export'})
    report.extend(x for x in docchecks if x['decision']!='ALLOW')
    return {'errors':[],'snapshot_sha256':h,'claims':out,'draft_candidate_ids':[x['claim_id'] for x in kept],'document_checks':docchecks,'export_ready':bool(out) and len(kept)==len(out) and all(x['decision'] in ('ALLOW','WARN') for x in docchecks),'review_report':report,'disclaimer':'Internal gate only; not legal certification. PASS relies on trusted external attestations.'}
if __name__=='__main__':
    args=[json.loads(Path(p).read_text(encoding='utf-8')) for p in sys.argv[1:]]
    print(json.dumps(evaluate(*args),ensure_ascii=False,indent=2))
