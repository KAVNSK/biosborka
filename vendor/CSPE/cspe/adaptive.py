"""Bounded multithreshold search for disjoint exact observed subfamilies."""
from itertools import combinations
from cspe.chemistry.clustering_engine import ClusteringEngine
from cspe.markush import candidates, select, heavy


def adaptive_groups(molecules, matrix, threshold):
    """Try global Butina partitions, then pair recovery for uncovered graphs.

    Only exact models with >=50% fixed atoms in every member are accepted.
    Threshold is the lower limit for pairwise similarity within each proposed family.
    Greedy coverage selection is deterministic, not a global optimum.
    """
    n=len(molecules)
    levels=sorted({threshold, *(x for x in (.65,.7,.75,.8,.85,.9,.95) if x>threshold)})
    engine=ClusteringEngine()
    proposed={tuple(sorted(g)) for t in levels for g in engine.cluster(matrix,t) if len(g)>1}
    cache={}; tested={}; failures=[]
    def attempt(group):
        group=tuple(sorted(group))
        if group in tested: return tested[group]
        tested[group]=None
        if len(group)<2 or any(matrix[i,j]+1e-12<threshold for i,j in combinations(group,2)):
            return None
        records=[molecules[i] for i in group]
        try:
            model,ev=select(candidates('TEMP',records,cache=cache),records)
            if model and model['validation']['constant_atoms']/max(heavy(r['canonical_smiles']) for r in records)>=.5:
                tested[group]=model
        except Exception as exc:
            failures.append({'indices':list(group),'error':str(exc)})
        return tested[group]
    for g in sorted(proposed,key=lambda g:(-len(g),g)):
        attempt(g)
    # Include compatible pairs; this avoids leaving a member unrepresented merely
    # because it fell outside a Butina centroid's partition. Bound large inputs.
    pairs=sorted(((i,j) for i,j in combinations(range(n),2) if matrix[i,j]+1e-12>=threshold),key=lambda g:(-matrix[g[0],g[1]],g))
    for g in pairs[:1000]: attempt(g)
    valid=[(g,m) for g,m in tested.items() if m]
    used=set(); selected=[]
    while True:
        eligible=[(g,m) for g,m in valid if not used.intersection(g)]
        if not eligible: break
        g,m=min(eligible,key=lambda x:(-len(x[0]),-x[1]['validation']['constant_fraction_pct'],x[0]))
        selected.append((g,m)); used.update(g)
        # Salvage the residual portion of overlapping candidates.
        for old,_ in list(valid):
            rest=tuple(i for i in old if i not in used)
            if len(rest)>=2 and rest not in tested:
                m2=attempt(rest)
                if m2: valid.append((rest,m2))
    selected.extend(((i,),None) for i in range(n) if i not in used)
    return selected, {'threshold':threshold,'levels':levels,'tested_groups':len(tested),'valid_groups':sum(m is not None for m in tested.values()),'covered':len(used),'total':n,'pair_limit':1000,'pairs_available':len(pairs),'errors':failures}
