"""Conservative candidate generation and selection, refactored from cells 40–42."""
from collections import defaultdict
from rdkit import Chem, rdBase
from rdkit.Chem import Draw, rdDepictor
from cspe.chemistry.linker_engine import LinkerEngine
from cspe.chemistry.multi_region_engine import MultiRegionEngine
from cspe.chemistry.recursive_fragment_engine import RecursiveFragmentEngine
from cspe.validation.markush_validator import MarkushValidator

V = MarkushValidator()

def heavy(s):
    return Chem.MolFromSmiles(s).GetNumHeavyAtoms()

def common_decomposition(records, engine, multi=False, cache=None):
    by_id = {}
    for r in records:
        cache_key = (multi, r['canonical_smiles'])
        if cache is not None and cache_key in cache:
            grouped = cache[cache_key]
        else:
            grouped = defaultdict(list)
            for c in engine.decompose(r['canonical_smiles']):
                grouped[c['core_key']].append(c)
            if cache is not None:
                cache[cache_key] = grouped
        by_id[r['molecule_id']] = grouped
    keys = set.intersection(*(set(g) for g in by_id.values()))
    for key in sorted(keys, key=lambda k: (-sum(map(heavy,k)),k)):
        selected = {}
        for r in records:
            mid = r['molecule_id']
            for c in by_id[mid][key]:
                fields = ['fragment_a','fragment_x','fragment_b','fragment_r'] if multi else ['fragment_a','linker','fragment_b']
                try:
                    if V.reconstruct([c[f] for f in fields]) == r['canonical_smiles']:
                        selected[mid] = c
                        break
                except Exception:
                    continue
        if len(selected) == len(records):
            return selected
    return None

def registry(values, prefix):
    return {s:f'{prefix}{i}' for i,s in enumerate(sorted(set(values)),1)}

def candidates(cluster_id, records, cache=None):
    if len(records)<2: return []
    out=[]
    for multi,engine in [(False,LinkerEngine()),(True,MultiRegionEngine())]:
        d=common_decomposition(records,engine,multi,cache)
        if not d: continue
        first=next(iter(d.values()))
        model=dict(cluster_id=cluster_id,markush_type='CONSERVATIVE',strategy='MULTI_REGION' if multi else 'VARIABLE_LINKER',fragment_a=first['fragment_a'],fragment_b=first['fragment_b'],source_molecules=list(d))
        if not multi:
            model['allowed_linkers']=[dict(variant_id=vid,linker_smiles=s,source_molecules=[k for k,c in d.items() if c['linker']==s]) for s,vid in registry([c['linker'] for c in d.values()],'L').items()]
        else:
            x=registry([c['fragment_x'] for c in d.values()],'X'); r=registry([c['fragment_r'] for c in d.values()],'R')
            model['x_variants']={v:s for s,v in x.items()}; model['r_variants']={v:s for s,v in r.items()}
            pairs=defaultdict(list)
            for mid,c in d.items(): pairs[x[c['fragment_x']],r[c['fragment_r']]].append(mid)
            model['allowed_combinations']=[dict(x_id=a,r_id=b,source_molecules=ids) for (a,b),ids in sorted(pairs.items())]
        out.append(model)
        if multi and len(model['r_variants'])>1:
            ref=RecursiveFragmentEngine()
            by_variant={k:ref.decompose(s) for k,s in model['r_variants'].items()}
            keys=set.intersection(*({c['constant_fragment'] for c in v} for v in by_variant.values()))
            if keys:
                c=min(keys,key=lambda s:(-heavy(s),s))
                y={k.replace('R','Y',1):next(a['variable_fragment'] for a in v if a['constant_fragment']==c) for k,v in by_variant.items()}
                refined={k:v for k,v in model.items() if k not in ('r_variants','allowed_combinations')}
                refined.update(strategy='RECURSIVE_MULTI_REGION',fragment_c=c,y_variants=y,allowed_combinations=[dict(x_id=a['x_id'],y_id=a['r_id'].replace('R','Y',1),source_molecules=a['source_molecules']) for a in model['allowed_combinations']])
                out.append(refined)
    return out

def evaluate(model,records):
    report=V.validate(model,[r['canonical_smiles'] for r in records])
    fixed=[model[k] for k in ('fragment_a','fragment_b','fragment_c') if k in model]
    if model['strategy']=='VARIABLE_LINKER': sets=[{a['linker_smiles'] for a in model['allowed_linkers']}]
    else: sets=[{model[k][a[idkey]] for a in model['allowed_combinations']} for k,idkey in [('x_variants','x_id'),('r_variants','r_id'),('y_variants','y_id')] if k in model]
    for s in sets:
        if len(s)==1:fixed.append(next(iter(s)))
    count=sum(map(heavy,fixed))
    # Also validate per-source provenance, not just unordered set coverage.
    source={r['molecule_id']:r['canonical_smiles'] for r in records}; seen=[]; errors=[]
    variants=model.get('allowed_linkers',model.get('allowed_combinations',[]))
    for fragments,variant in zip(V.enumerate_model(model),variants):
        try:
            smi=V.reconstruct(fragments)
            for mid in variant['source_molecules']:
                seen.append(mid)
                if source.get(mid)!=smi: errors.append(f'Provenance mismatch: {mid}')
        except Exception as e: errors.append(str(e))
    if sorted(seen)!=sorted(source):errors.append('Source membership mismatch')
    report['provenance_errors']=errors
    report['exact_set_match']=report['exact_set_match'] and not errors
    return dict(strategy=model['strategy'],cluster_id=model['cluster_id'],constant_atoms=count,constant_fraction_pct=100*sum(count/heavy(r['canonical_smiles']) for r in records)/len(records),variable_regions=sum(len(s)>1 for s in sets),**report)

def select(models,records):
    evaluations=[evaluate(m,records) for m in models]
    priority={'VARIABLE_LINKER':1,'MULTI_REGION':2,'RECURSIVE_MULTI_REGION':3}
    valid=[i for i,e in enumerate(evaluations) if e['exact_set_match']]
    if not valid:return None,evaluations
    i=min(valid,key=lambda i:(-evaluations[i]['constant_atoms'],evaluations[i]['variable_regions'],priority[models[i]['strategy']]))
    return dict(models[i],validation=evaluations[i]),evaluations

def render(model,path,*,layout=None):
    strategy=model['strategy']; a=model['fragment_a']; b=model['fragment_b']
    labels={100:'L'} if strategy=='VARIABLE_LINKER' else {100:'X',200:'R' if strategy=='MULTI_REGION' else 'Y'}
    parts=[a,'[*:1]-[100*]-[*:2]',b]
    if strategy=='MULTI_REGION':parts+=['[*:3]-[200*]']
    elif strategy=='RECURSIVE_MULTI_REGION':parts+=['[*:3]-[200*]-[*:4]',model['fragment_c']]
    mol=Chem.molzip(Chem.MolFromSmiles('.'.join(parts)));Chem.SanitizeMol(mol)
    prepare = layout or rdDepictor.Compute2DCoords
    prepare(mol)
    drawer=Draw.rdMolDraw2D.MolDraw2DSVG(1200,500)
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum()==0:drawer.drawOptions().atomLabels[atom.GetIdx()]=labels[atom.GetIsotope()]
    drawer.DrawMolecule(mol);drawer.FinishDrawing();path.write_text(drawer.GetDrawingText(),encoding='utf-8')
    model['visualization_smiles']=Chem.MolToSmiles(mol)
    model['visualization_file']=f'markush/{path.name}'
    # The placeholders in the illustration are not chemical atoms.
    png=Draw.rdMolDraw2D.MolDraw2DCairo(1200,500)
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum()==0:png.drawOptions().atomLabels[atom.GetIdx()]=labels[atom.GetIsotope()]
    png.DrawMolecule(mol);png.FinishDrawing();path.with_suffix('.png').write_bytes(png.GetDrawingText())
    variants={}
    if strategy=='VARIABLE_LINKER':variants['L']={r['variant_id']:r['linker_smiles'] for r in model['allowed_linkers']}
    else:
        for k in ('x_variants','r_variants','y_variants'):
            if k in model:variants[k[0].upper()]=model[k]
    model['variant_visualizations']={}
    for label,registry in variants.items():
        fragments = [Chem.MolFromSmiles(smiles) for smiles in registry.values()]
        for fragment in fragments:
            prepare(fragment)
        svg=Draw.MolsToGridImage(fragments,molsPerRow=4,subImgSize=(350,300),legends=list(registry),useSVG=True)
        target=path.with_name(f'{path.stem}_{label}.svg');target.write_text(svg,encoding='utf-8')
        model['variant_visualizations'][label]=f'markush/{target.name}' 
