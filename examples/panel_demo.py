"""Synthetic panel layout: deterministic placement, typed CAD edits, readback and BOM.
All dimensions, device footprints and tags are fictitious. Not for construction.
"""
from dataclasses import dataclass, asdict
from pathlib import Path
import hashlib, json, sys
import ezdxf
from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts import AddPolyline, AddText, AddDimension, CreateLayer, InsertBlock, Plan
from autocad_agentico.contracts.order import Component, OrderSpec
from autocad_agentico.services.placement import MountingProfile, RailSpec, Rect, solve, check_layout, footprint_rect, rail_axis_y
from autocad_agentico.services.verify import verify_result
from autocad_agentico.services.bom import build_bom, bom_csv

@dataclass(frozen=True)
class Asset:
    title: str
    width_mm: float
    height_mm: float
    ins_dx_mm: float = 0
    ins_dy_mm: float = 0

CAT = {
    'MAIN': Asset('Main isolator', 44, 90),
    'MCB': Asset('Protection device', 28, 90),
    'PSU': Asset('DC supply', 85, 100),
    'CONTACT': Asset('Contactor', 52, 94),
    'CPU': Asset('PLC controller', 105, 100),
    'IO': Asset('I/O module', 68, 100),
    'RELAY': Asset('Interface relay', 23, 78),
    'TERM': Asset('Terminal block', 17, 58),
}
GROUPS = {
    'power': [('MAIN', ('Q0',)), ('MCB', ('Q1','Q2','Q3')), ('PSU', ('PS1',)), ('CONTACT', ('K1','K2'))],
    'control': [('CPU', ('PLC1',)), ('IO', ('DI1','DO1')), ('RELAY', ('KA1','KA2','KA3','KA4'))],
    'terminal': [('TERM', tuple(f'X{i}' for i in range(1,13)))],
}
LAYERS = {'PLATE': 8, 'DIN': 9, 'DUCT': 8, 'POWER': 30, 'CONTROL': 4, 'TERMINAL': 3, 'LABEL': 7, 'DIM': 9, 'ROUTE': 5}

def rectangle(x,y,w,h):
    return ((x,y),(x+w,y),(x+w,y+h),(x,y+h))
def rectop(layer,x,y,w,h):
    return AddPolyline(layer,rectangle(x,y,w,h),True)
def line(layer,*p):
    return AddPolyline(layer,tuple(p))
def txt(layer,x,y,height,value):
    return AddText(layer,(x,y),height,value)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def block_for(doc, ref, a):
    b=doc.blocks.new('DEMO_'+ref); w,h=a.width_mm,a.height_mm
    attrib={'layer':'0','color':0}
    def poly(pts,close=False): b.add_lwpolyline(pts,close=close,dxfattribs=attrib)
    def box(x,y,ww,hh): poly(rectangle(x,y,ww,hh),True)
    def circle(x,y,r): b.add_circle((x,y),r,dxfattribs=attrib)
    box(0,0,w,h); box(2,2,w-4,h-4)
    if ref in ('MAIN','MCB','CONTACT'):
        box(w*.17,h*.33,w*.66,h*.32);box(w*.30,h*.41,w*.40,h*.13)
        for yy in (12,h-12):
            for xx in (w*.28,w*.72): circle(xx,yy,2.4)
        poly(((3,h*.24),(w-3,h*.24)));poly(((3,h*.76),(w-3,h*.76)))
    elif ref=='PSU':
        box(7,22,w-14,h-49)
        for y in range(28,64,7):poly(((13,y),(w-13,y)))
        for x in range(10,int(w)-5,12):circle(x,11,2)
        circle(w-12,h-14,3)
    elif ref in ('CPU','IO'):
        box(6,23,w-12,h-51)
        for x in range(10,int(w)-6,11):
            circle(x,10,2.2);circle(x,h-10,2.2)
        if ref=='CPU':
            box(12,35,26,21);box(48,35,17,15);box(70,35,17,15)
            for x in range(15,86,10):circle(x,68,1.8)
        else:
            for y in range(31,70,7):
                circle(14,y,1.6);poly(((23,y),(w-9,y)))
    else:
        box(3,h*.26,w-6,h*.48)
        for y in (h*.15,h*.85):circle(w/2,y,min(2.5,w*.17))
        if ref=='RELAY':box(w*.28,h*.4,w*.44,h*.19)
    b.add_attdef('ASSET_ID',(1,1),height=1,dxfattribs={'flags':1,'layer':'0','color':0})
    b.add_attdef('TAG',(2,h-21 if h>80 else h-18),height=6 if w>20 else 4,dxfattribs={'layer':'0','color':0})


def main():
    out=Path(sys.argv[1] if len(sys.argv)>1 else 'panel-output')
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):raise SystemExit('Use a new empty output directory.')
    components=tuple(Component('DEMO_VENDOR',ref,tags) for entries in GROUPS.values() for ref,tags in entries)
    groups={tag:group for group,entries in GROUPS.items() for ref,tags in entries for tag in tags}
    order=OrderSpec('PANEL-DEMO','00','1.0','ENC-DEMO','mm',600,720,components)
    rails=(RailSpec('DIN-1',535,65,535,110),RailSpec('DIN-2',330,65,535,110),RailSpec('DIN-3',125,65,535,110))
    ducts=(Rect(22,95,52,670),Rect(548,95,578,670),Rect(65,480,535,510),Rect(65,275,535,305),Rect(65,70,535,100))
    profile=MountingProfile('1.0',20,6,12,rails,channels=ducts,group_order=('power','control','terminal'),group_rails=(('power','DIN-1'),('control','DIN-2'),('terminal','DIN-3')),center_on_rail=True)
    resolve=lambda m,r: CAT.get(r) if m=='DEMO_VENDOR' else None
    layout=solve(order,resolve,profile,groups=groups)
    issues=check_layout(order,layout,resolve,profile)
    assert layout.complete and not issues,(layout.unplaced,issues)
    (out/'placement.json').write_text(json.dumps({'order':asdict(order),'profile':asdict(profile),'placements':[asdict(p) for p in layout.placements]},indent=2),encoding='utf8')
    doc=ezdxf.new('R2018',setup=True);doc.header['$INSUNITS']=4
    for ref,asset in CAT.items():block_for(doc,ref,asset)
    base=out/'00-empty.dxf';doc.saveas(base)
    adapter=OfflineAdapter();receipts=[]
    def apply(source,target,ops,n):
        ref=adapter.open_document(source);plan=Plan(f'panel-stage-{n}',f'panel-run-{n}',str(ref.path),ref.sha256,'mm',tuple(ops),frozenset("DEMO_"+ref for ref in CAT))
        result=adapter.apply_plan(ref,plan,target);result=verify_result(adapter,ref,plan,result,tolerance_mm=1e-6)
        assert result.verified,[(c.name,c.message) for c in result.checks if not c.passed]
        receipts.append({'stage':n,'operations':len(ops),'source_sha256':sha(source),'result_sha256':sha(target),'checks':[{'name':c.name,'passed':c.passed} for c in result.checks]})
    # Stage 1: plate, rails, duct keepouts and technical frame.
    ops=[CreateLayer(k,v) for k,v in LAYERS.items()]
    ops.extend([rectop('PLATE',0,0,600,720),rectop('PLATE',12,12,576,696),txt('LABEL',20,688,13,'PANEL-DEMO | MOUNTING PLATE')])
    for rail in rails:
        y=rail_axis_y(rail);ops.extend([rectop('DIN',rail.x_start_mm,y-17.5,rail.x_end_mm-rail.x_start_mm,35),line('DIN',(rail.x_start_mm,y-8),(rail.x_end_mm,y-8)),line('DIN',(rail.x_start_mm,y+8),(rail.x_end_mm,y+8))])
    for q in ducts:
        w,h=q.width,q.height;ops.append(rectop('DUCT',q.x0,q.y0,w,h));ops.append(rectop('DUCT',q.x0+4,q.y0+4,w-8,h-8))
        if w>h:
            for x in range(int(q.x0+9),int(q.x1-5),12):ops.append(line('DUCT',(x,q.y0+4),(x,q.y0+10)));ops.append(line('DUCT',(x,q.y1-10),(x,q.y1-4)))
        else:
            for y in range(int(q.y0+9),int(q.y1-5),12):ops.append(line('DUCT',(q.x0+4,y),(q.x0+10,y)));ops.append(line('DUCT',(q.x1-10,y),(q.x1-4,y)))
    stage1=out/'01-infrastructure.dxf';apply(base,stage1,ops,1)
    # Stage 2: real block inserts using the independently computed layout.
    ops=[]
    for placement in layout.placements:
        ref=placement.reference;grp=groups[placement.tag];layer=grp.upper()
        ops.append(InsertBlock(layer,'DEMO_'+ref,placement.position,placement.rotation_deg,1.0,attributes=(('ASSET_ID','DEMO_VENDOR/'+ref),('TAG',placement.tag)),provenance_tag=placement.tag))
    stage2=out/'02-components.dxf';apply(stage1,stage2,ops,2)
    # Stage 3: document dimensions, routing corridors and technical schedule.
    ops=[AddDimension('DIM',(0,0),(600,0),-35,'horizontal',9),AddDimension('DIM',(0,0),(0,720),-35,'vertical',9),txt('LABEL',65,656,9,'01 | POWER & DISTRIBUTION'),txt('LABEL',65,451,9,'02 | CONTROL & I/O'),txt('LABEL',65,246,9,'03 | FIELD TERMINALS'),txt('LABEL',16,42,7,'DEMO ONLY - NO ELECTRICAL CONNECTION ASSIGNMENT'),txt('LABEL',16,22,7,'HUMAN REVIEW REQUIRED / NOT FOR CONSTRUCTION')]
    # The dashed centerlines identify routing space only; they do not represent connected wires.
    for y in (85,290,495):
        for x in range(75,525,28):ops.append(line('ROUTE',(x,y),(x+14,y)))
    for x in (37,563):
        for y in range(110,660,28):ops.append(line('ROUTE',(x,y),(x,y+14)))
    final=out/'03-panel.dxf';apply(stage2,final,ops,3)
    info=adapter.inspect_document(adapter.open_document(final));bom=build_bom(order,resolve,info)
    assert bom['coincide_con_cad'],bom['problems'];(out/'bom.csv').write_text(bom_csv(bom),encoding='utf8')
    result_doc=ezdxf.readfile(final);audit=result_doc.audit();assert not audit.errors and not audit.fixes
    report={'synthetic':True,'plate_mm':[600,720],'components_requested':sum(c.quantity for c in components),'components_placed':len(layout.placements),'layout_issues':len(issues),'bom_matches_blocks':bom['coincide_con_cad'],'bom_pending_sections':bom['pendientes'],'cad_audit_errors':len(audit.errors),'cad_audit_fixes':len(audit.fixes),'stages':receipts,'status':'GEOMETRY VERIFIED; HUMAN REVIEW REQUIRED; NOT FOR CONSTRUCTION'}
    (out/'verification.json').write_text(json.dumps(report,indent=2),encoding='utf8');print(json.dumps(report,indent=2))
if __name__=='__main__':main()
