"""Independent entry point. No notebook globals or fixed patent identities."""
from pathlib import Path
import json, csv
from collections import defaultdict
from rdkit import Chem, rdBase
from cspe.models import ExtractedRecord
from cspe.chemistry.identity import ChemicalIdentity
from cspe.chemistry.fingerprint_engine import FingerprintEngine
from cspe.chemistry.similarity_engine import SimilarityEngine
from cspe.chemistry.clustering_engine import ClusteringEngine
from cspe.chemistry.mcs_engine import MCSEngine
from cspe.markush import candidates, select, render


def dump(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str,allow_nan=False),encoding='utf-8')

def csv_dump(path,rows):
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',encoding='utf-8',newline='') as f:
        if fields:
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

class CSPEPipeline:
    def __init__(self, similarity_threshold=0.6, ocsr=None, adaptive_markush=False, *, depiction_layout=None):
        if not 0<=similarity_threshold<=1:raise ValueError('threshold must be in [0,1]')
        self.threshold=similarity_threshold
        self.adaptive_markush=adaptive_markush
        self.depiction_layout = depiction_layout
        self.ocsr=ocsr # None or explicit paths to isolated model environments

    def run(self,input_dir,output_dir):
        from cspe.parsers.file_router import FileRouter
        from cspe.parsers.chemical_parser import ChemicalParser
        from cspe.parsers.table_parser import TableParser
        from cspe.parsers.pdf_parser import PDFParser
        from cspe.parsers.docx_parser import DOCXParser
        from cspe.parsers.image_parser import ImageParser
        from cspe.parsers.excel_image_parser import ExcelImageParser
        input_dir=Path(input_dir).resolve();out=Path(output_dir).resolve()
        if out==input_dir or input_dir in out.parents:raise ValueError('Output must be outside input directory')
        registry=FileRouter.scan_directory(input_dir)
        self._prepare(out)
        records=[]; unresolved=[]
        parsers={'pdf':PDFParser(out/'workspace/pdf'),'word':DOCXParser(out/'workspace/docx'),'image':ImageParser(out/'workspace/images'),'excel':TableParser(),'csv':TableParser(),'tsv':TableParser()}
        chem=ChemicalParser()
        for f in registry:
            path=Path(f['file_path']); kind=f['file_type']; parsed=[]
            try:
                if path.suffix.lower() in chem.SUPPORTED_FORMATS:parsed=chem.parse(path)
                elif kind in parsers:
                    parsed=parsers[kind].parse(path)
                    if kind=='excel':parsed+=ExcelImageParser(out/'workspace/excel').parse(path)
                else:
                    unresolved.append(dict(source_file=str(path),reason='UNSUPPORTED_FORMAT'));continue
                if not parsed:unresolved.append(dict(source_file=str(path),reason='NO_EXTRACTED_RECORDS'))
                records.extend(parsed)
                if not any(r.content_type in ('molecular_graph','smiles','inchi','image','page_image','chemical_image') for r in parsed):
                    unresolved.append(dict(source_file=str(path),reason='NO_EXTRACTABLE_STRUCTURE'))
            except Exception as e:unresolved.append(dict(source_file=str(path),reason='PARSER_ERROR',error=str(e)))
        dump(out/'file_registry.json',registry)
        dump(out/'extracted_records.json',[r.to_dict() for r in records])
        direct=[]; images=[]
        for r in records:
            if r.content_type in ('molecular_graph','smiles','inchi'):
                direct.append((r,r.content))
            elif r.content_type in ('image','page_image','chemical_image'):images.append(r)
            elif r.content_type=='extraction_error':unresolved.append(dict(record=r.to_dict(),reason='EXTRACTION_ERROR'))
        # Full document parsing preserves text and experimental records, but does not infer graphs from prose.
        if images and not self.ocsr:
            unresolved.extend(dict(record=r.to_dict(),reason='OCSR_NOT_CONFIGURED') for r in images)
        elif images:
            self._recognize(images,direct,unresolved,out)
        return self._finish(direct,unresolved,out)

    def run_smiles(self,smiles,output_dir):
        out=Path(output_dir).resolve();self._prepare(out)
        pairs=[(ExtractedRecord('direct_input','smiles','smiles',f'row_{i}',original_compound_id=str(i),content=s),s) for i,s in enumerate(smiles,1)]
        return self._finish(pairs,[],out)

    @staticmethod
    def _prepare(out):
        if out.exists() and any(out.iterdir()):raise FileExistsError(f'Use a new empty output directory: {out}')
        out.mkdir(parents=True,exist_ok=True)
        (out/'markush').mkdir()

    def _recognize(self,images,direct,unresolved,out):
        from cspe.recognition.segmentation_engine import SegmentationEngine
        from cspe.recognition.molscribe_engine import MolScribeEngine
        from cspe.recognition.decimer_engine import DECIMEREngine
        from cspe.validation.dual_model_validator import DualModelValidator
        from cspe.recognition.image_preparation_engine import ImagePreparationEngine
        try:
            cfg=self.ocsr
            seg=SegmentationEngine(out,python_path=cfg['segmentation_python'])
            # Excel images are not assumed to be single compounds unless explicitly requested.
            if cfg.get('excel_single_structure',False):
                for r in images:
                    if r.source_format=='excel':r.metadata['single_structure_confirmed']=True
            prep=ImagePreparationEngine(seg)
            prepared=prep.process(images,mode='auto')
            dump(out/'prepared_images.json',[r.to_dict() for r in prepared])
            dump(out/'segmentation_report.json',prep.last_report)
            seen={r.metadata.get('parent_record_id') for r in prepared}
            unresolved.extend(dict(record=r.to_dict(),reason='NO_SEGMENT') for r in images if r.record_id not in seen and r.content_type!='chemical_image')
            m=MolScribeEngine(out,python_path=cfg['molscribe_python'],checkpoint_path=cfg['molscribe_checkpoint']).process(prepared)
            d=DECIMEREngine(out,python_path=cfg['decimer_python']).process(prepared)
            mi={r.metadata['parent_record_id']:r for r in m};di={r.metadata['parent_record_id']:r for r in d}
            val=DualModelValidator(); reports=[]
            for r in prepared:
                mr=mi.get(r.record_id);dr=di.get(r.record_id)
                result=val.compare(mr.content if mr else None,dr.content if dr else None)
                report=dict(record=r.to_dict(),molscribe_prediction=mr.to_dict() if mr else None,decimer_prediction=dr.to_dict() if dr else None,**result)
                reports.append(report)
                # Agreement is not proof of correct extraction: require explicit approval for images.
                if result['validation_status']=='CONSENSUS' and cfg.get('accept_consensus',False):
                    r.metadata.update(ocsr_validation=result,source_status='OCSR_CONSENSUS_UNREVIEWED')
                    direct.append((r,result['selected_smiles']))
                else:unresolved.append(dict(**report,reason='OCSR_REVIEW_REQUIRED'))
            dump(out/'ocsr_validation.json',reports)
        except Exception as e:unresolved.extend(dict(record=r.to_dict(),reason='OCSR_ERROR',error=str(e)) for r in images)

    def _finish(self,pairs,unresolved,out):
        identity=ChemicalIdentity(); by_graph={}
        for r,s in pairs:
            try:
                if not isinstance(s,str) or not s.strip():raise ValueError('Empty structure')
                mol=Chem.MolFromInchi(s) if r.content_type=='inchi' else Chem.MolFromSmiles(s)
                if mol is None or mol.GetNumHeavyAtoms()==0 or any(a.GetAtomicNum()==0 for a in mol.GetAtoms()):raise ValueError('Invalid or query graph')
                if len(Chem.GetMolFrags(mol))!=1:raise ValueError('Disconnected structure requires review')
                canonical=Chem.MolToSmiles(Chem.RemoveHs(mol),isomericSmiles=True)
                info=identity.analyze(canonical)
                if not info.get('valid'):raise ValueError('Identity validation failed')
                if canonical not in by_graph:
                    by_graph[canonical]=dict(info,canonical_smiles=canonical,molecule_id=f'MOL_{len(by_graph)+1:04d}',sources=[])
                by_graph[canonical]['sources'].append(r.to_dict())
            except Exception as e:unresolved.append(dict(record=r.to_dict(),reason='INVALID_OR_UNSUPPORTED_GRAPH',error=str(e)))
        molecules=list(by_graph.values());models=[];evaluations=[];clusters=[];all_candidates=[];mcs_reports=[]
        if molecules:
            fps=FingerprintEngine().generate_batch(list(by_graph));matrix=SimilarityEngine().similarity_matrix(fps)
            if self.adaptive_markush:
                from cspe.adaptive import adaptive_groups
                selected_groups, diagnostics = adaptive_groups(molecules,matrix,self.threshold)
                dump(out/'adaptive_search.json',diagnostics)
            else:
                selected_groups=[(g,None) for g in ClusteringEngine().cluster(matrix,self.threshold)]
            for i,(idx,preselected) in enumerate(selected_groups,1):
                cid=f'CLUSTER_{i:03d}'; group=[molecules[j] for j in idx]
                for r in group:r['cluster_id']=cid
                cl=dict(cluster_id=cid,molecule_ids=[r['molecule_id'] for r in group],molecule_count=len(group),centroid=group[0]['molecule_id'])
                clusters.append(cl)
                if len(group)<2:cl['status']='SINGLETON_NO_MARKUSH';continue
                try:
                    mcs_reports.append(dict(cluster_id=cid,**MCSEngine().find([r['canonical_smiles'] for r in group])))
                    if preselected is not None:
                        chosen=dict(preselected,cluster_id=cid)
                        chosen['validation']=dict(chosen['validation'],cluster_id=cid)
                        all_candidates.append(chosen);evaluations.append(chosen['validation'])
                    else:
                        cand=candidates(cid,group);all_candidates.extend(cand)
                        chosen,ev=select(cand,group);evaluations.extend(ev)
                    if chosen is None:cl['status']='NO_VALID_MARKUSH';continue
                    render(chosen, out/'markush'/f'{cid}.svg', layout=self.depiction_layout)
                    models.append(chosen)
                    cl['status']='VALIDATED'
                except Exception as e:cl.update(status='MARKUSH_ERROR',error=str(e))
        dump(out/'molecules.json',molecules);dump(out/'clusters.json',clusters);dump(out/'markush_candidates.json',all_candidates);dump(out/'selected_markush_models.json',models);dump(out/'strategy_evaluation.json',evaluations);dump(out/'mcs_report.json',mcs_reports);dump(out/'unresolved.json',unresolved)
        csv_dump(out/'molecules.csv',[{k:v for k,v in m.items() if k!='sources'} for m in molecules]);csv_dump(out/'selected_strategies.csv',[m['validation'] for m in models])
        with Chem.SDWriter(str(out/'molecules.sdf')) as writer:
            for r in molecules:
                mol=Chem.MolFromSmiles(r['canonical_smiles']);mol.SetProp('_Name',r['molecule_id']);mol.SetProp('cluster_id',r['cluster_id']);writer.write(mol)
        report=dict(schema_version='1.0',rdkit_version=rdBase.rdkitVersion,threshold=self.threshold,adaptive_markush=self.adaptive_markush,molecule_count=len(molecules),cluster_count=len(clusters),selected_models=len(models),unresolved_records=len(unresolved),unresolved_clusters=[c['cluster_id'] for c in clusters if c['status']!='VALIDATED'],scope='Conservative observed graphs only; no activity or legal claim inference')
        report['status']='COMPLETE' if molecules and not unresolved and not report['unresolved_clusters'] else 'PARTIAL'
        dump(out/'run_report.json',report)
        return report
