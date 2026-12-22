"""Render the real staged synthetic DXF files into a README walkthrough.
Optional: Pillow installed. This is a CAD drawing visualization, not a live AutoCAD recording.
"""
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import ezdxf,json,csv,sys,math
from ezdxf.math import BoundingBox2d
from ezdxf.addons.drawing import RenderContext,Frontend,pymupdf,layout
from ezdxf.addons.drawing.config import Configuration,BackgroundPolicy,ColorPolicy

W,H=1440,880
BG='#0b1421'; SURF='#142339'; EDGE='#2c4056'; INK='#ebf5ff'; MUT='#9aafc4'; TEAL='#65e6ca'; BLUE='#7abaff'; GRID='#24374a'; GOLD='#f6bc69'
PAL={'PLATE':'#647b91','DIN':'#74869a','DUCT':'#526c83','POWER':'#ffb968','CONTROL':'#63d9ff','TERMINAL':'#8de6b0','LABEL':'#e6f0ff','DIM':'#b0c5d6','ROUTE':'#4c91c5','0':'#b8c5d4'}
FILL={'POWER':'#51391f','CONTROL':'#143f56','TERMINAL':'#194a37'}
FONT_DIR=Path('C:/Windows/Fonts')
def font(n,b=False):
    p=FONT_DIR/('segoeuib.ttf' if b else 'segoeui.ttf')
    if p.exists():return ImageFont.truetype(str(p),n)
    return ImageFont.truetype('DejaVuSans-Bold.ttf' if b else 'DejaVuSans.ttf',n)
def t(d,x,y,s,n=18,c=INK,b=False):d.text((x,y),str(s),font=font(n,b),fill=c)
def rr(d,box,fill,outline=None,r=12):d.rounded_rectangle(box,r,fill=fill,outline=outline,width=1)
def line(d,xy,c=EDGE,w=1):d.line(xy,fill=c,width=w,joint='curve')

def cad(d,doc,active,white=False):
    xx,yy,ww,hh=40,169,770,647
    rr(d,(xx,yy,xx+ww,yy+hh),'#f8fafc' if white else '#111e2c',EDGE,12)
    origin=(xx+125,yy+hh-45);sc=.79
    def p(v):return (origin[0]+float(v[0])*sc,origin[1]-float(v[1])*sc)
    if not white:
        for x in range(-50,651,25):line(d,(p((x,-50)),p((x,760))),GRID)
        for y in range(-50,761,25):line(d,(p((-55,y)),p((650,y))),GRID)
    color={**PAL,**({'PLATE':'#617184','DIN':'#64748b','DUCT':'#64748b','POWER':'#be6c17','CONTROL':'#006e95','TERMINAL':'#247a4b','LABEL':'#172333','DIM':'#45586a','ROUTE':'#2977a0','0':'#182333'} if white else {})}
    def draw_entity(e,parent=None):
        typ=e.dxftype();lay=parent or e.dxf.get('layer','0');c=color.get(lay,color['0']);width=2 if lay in ('POWER','CONTROL','TERMINAL') else 1
        if typ=='INSERT':
            if lay not in active:return
            for child in e.virtual_entities():draw_entity(child,lay)
            for attr in e.attribs:
                if attr.dxf.tag=='TAG':draw_entity(attr,'LABEL')
        elif lay not in active and parent is None:return
        elif typ=='LWPOLYLINE':
            pts=[p(a) for a in e.get_points('xy')]
            if e.closed:pts.append(pts[0])
            if len(pts)>1:line(d,pts,c,width)
        elif typ=='LINE':line(d,(p(e.dxf.start),p(e.dxf.end)),c,width)
        elif typ=='CIRCLE':
            x,y=p(e.dxf.center);a=e.dxf.radius*sc;d.ellipse((x-a,y-a,x+a,y+a),outline=c,width=width)
        elif typ in ('TEXT','ATTRIB','MTEXT'):
            value=e.dxf.text if typ!='MTEXT' else e.text
            if not value:return
            x,y=p(e.dxf.insert);n=max(7,round((e.dxf.char_height if typ=='MTEXT' else e.dxf.get('height',8))*sc*1.35));t(d,x,y-n,value,n,c,typ=='ATTRIB')
        elif typ=='DIMENSION':
            for child in e.virtual_entities():draw_entity(child,'DIM')
        elif typ=='SOLID':
            pts=[p(e.dxf.get(f'vtx{i}')) for i in range(4)];d.polygon(pts,fill=c)
    for e in doc.modelspace():
        if e.dxftype()!='INSERT':draw_entity(e)
    for e in doc.modelspace():
        if e.dxftype()!='INSERT' or e.dxf.layer not in active:continue
        # First outline of synthetic block gives its actual rectangular footprint.
        first=next(iter(e.virtual_entities()));pts=[p(v) for v in first.get_points('xy')]
        if len(pts)>=4:
            col=FILL.get(e.dxf.layer,'#26394a') if not white else {'POWER':'#fff1d9','CONTROL':'#d9f4ff','TERMINAL':'#dcf7e9'}.get(e.dxf.layer,'#f1f5f9')
            d.polygon(pts,fill=col)
    for e in doc.modelspace():
        if e.dxftype()=='INSERT':draw_entity(e)
    t(d,xx+14,yy+10,'MODEL SPACE / R2018' if not white else 'DRAWING REVIEW / DXF R2018',14,MUT if not white else '#48657e',True)
    # Coordinate axes are a visualization overlay, not drawing entities.
    loc=(xx+18,yy+hh-20);line(d,(loc,(loc[0]+32,loc[1])),GOLD,2);line(d,(loc,(loc[0],loc[1]-32)),TEAL,2);t(d,loc[0]+34,loc[1]-12,'X',12,GOLD,True);t(d,loc[0]-5,loc[1]-47,'Y',12,TEAL,True)
    return


def main():
    root=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(exist_ok=True,parents=True)
    receipt=json.loads((root/'verification.json').read_text());assert receipt['components_requested']==receipt['components_placed'] and receipt['layout_issues']==0 and receipt['bom_matches_blocks'] and not receipt['cad_audit_errors'] and all(c['passed'] for s in receipt['stages'] for c in s['checks'])
    docs=[ezdxf.readfile(root/x) for x in ('00-empty.dxf','01-infrastructure.dxf','02-components.dxf','03-panel.dxf')]
    bom=list(csv.DictReader((root/'bom.csv').open(),delimiter=';'));count=receipt['components_placed'];ops=sum(s['operations'] for s in receipt['stages']);checks=sum(len(s['checks']) for s in receipt['stages'])
    initial={'PLATE','DIN','DUCT','LABEL'};full=set(PAL)
    stages=[
      (0,set(),False,'01 / DEFINE THE ORDER','600 x 720 mm mounting plate','Input', '26 devices · 8 generic references','OrderSpec + declared footprints'),
      (1,initial,False,'02 / BUILD THE INFRASTRUCTURE','Plate, 3 DIN rails and 5 duct zones','447 typed operations','Explicit keep-outs and spacing','CreateLayer + AddPolyline'),
      (2,initial|{'POWER'},False,'03 / PLACE POWER DEVICES','Main switch, protection, supply, contactors','7 / 26 devices','Deterministic placement across DIN rails','solve(order, profile)'),
      (2,initial|{'POWER','CONTROL'},False,'03 / PLACE CONTROL DEVICES','PLC, I/O and interface relays','14 / 26 devices','Place blocks with tags and declared footprints','InsertBlock + approved block list'),
      (2,initial|{'POWER','CONTROL','TERMINAL'},False,'03 / PLACE FIELD TERMINALS','Terminal row installed in drawing','26 / 26 devices','Independent spacing and footprint check','check_layout()'),
      (3,full,False,'04 / ADD ROUTING AND DOCUMENTATION','Duct paths, dimensions and drawing labels',f'{ops} typed operations','Routing corridors only; no wire assignment','AddDimension + AddText'),
      (3,full,True,'05 / VERIFY AND HAND OVER FOR REVIEW','DXF re-opened · geometry and BOM verified','GEOMETRY VERIFIED','Not for construction; qualified review required','verify_result() + build_bom()')]
    native_path=root/'native-review'/'native-check-summary.json'
    native=json.loads(native_path.read_text()) if native_path.exists() else None
    if native and native['dwg_reopened'] and native['dwg_audit_errors']==0 and native['dwg_model_inserts']==count:
        stages.append((3,full,True,'06 / NATIVE AUTOCAD DWG CHECK','Actual DWG saved and reopened with AutoCAD 2021 Core Console','DWG READBACK PASSED','26 block inserts / 2 dimensions / 0 audit errors','AUDIT / SAVEAS 2018 / REOPEN'))
    frames=[];dur=[]
    for k,(di,active,white,title,desc,stat,sub,code) in enumerate(stages):
        im=Image.new('RGB',(W,H),BG);d=ImageDraw.Draw(im)
        t(d,40,20,'AutoCAD Agentico',40,INK,True);t(d,42,70,'AGENT-ASSISTED ELECTRICAL CAD  /  SYNTHETIC PANEL DESIGN',17,TEAL,True)
        rr(d,(1135,24,1397,65),SURF,EDGE);t(d,1152,34,'ACTUAL DXF WORKFLOW',20,TEAL,True)
        t(d,40,114,title,28,INK,True);t(d,40,146,desc,16,MUT)
        cad(d,docs[di],active,white)
        if k==0:
            rr(d,(100,245,745,720),SURF,EDGE,18);t(d,130,270,'SYNTHETIC PANEL ORDER',27,TEAL,True)
            t(d,130,315,'3 DIN rows / 5 routing zones / 600 x 720 mm',20,MUT)
            for j,row in enumerate(bom):
                y=372+j*37;line(d,((130,y+30),(710,y+30)),EDGE);t(d,130,y,row['descripcion'],19,INK);t(d,660,y,row['cantidad'],19,TEAL,True)
        x=840
        rr(d,(x,169,1398,244),SURF,EDGE,12);t(d,x+20,184,stat,28,TEAL,True);t(d,x+20,218,sub,17,MUT)
        rr(d,(x,260,1398,350),SURF,EDGE,12);t(d,x+20,271,'WORKFLOW',15,MUT,True);t(d,x+20,300,code,21,INK,True)
        rr(d,(x,366,1398,621),SURF,EDGE,12);t(d,x+20,380,'MATERIAL SCHEDULE  /  FICTIONAL',19,INK,True)
        for j,row in enumerate(bom):
            yy=413+j*25;t(d,x+20,yy,row['descripcion'],15,MUT if k<6 else INK);t(d,1345,yy,row['cantidad'],15,TEAL,True)
            if j<7:line(d,((x+20,yy+23),(1375,yy+23)),EDGE)
        rr(d,(x,637,1398,816),SURF,EDGE,12);t(d,x+20,650,'VALIDATION GATE',19,INK,True)
        tests=[f'{count}/{count} devices placed','0 layout violations','0 DXF audit errors','BOM matches inserted blocks',f'{checks} readback checks passed']
        for j,s in enumerate(tests):
            yy=685+j*25;done=k>=6 or (j<2 and k>=4);c=TEAL if done else MUT
            rr(d,(x+20,yy+4,x+31,yy+15),c,None,3);t(d,x+43,yy,s if done else s.replace('passed','to verify'),16,c,done)
        for j in range(len(stages)):
            rr(d,(40+j*(1360//len(stages)),839,40+j*(1360//len(stages))+(1360//len(stages))-14,846),TEAL if j<=k else EDGE,None,3)
        t(d,40,854,'SYNTHETIC DESIGN   •   NO PRODUCTION DATA   •   NOT FOR CONSTRUCTION',14,MUT,True)
        frames.append(im);dur.append(1200 if k in (2,3) else 1700 if k<6 else 3800)
    frames[-1].save(out/'panel-demo-poster.png',optimize=True)
    frames[0].save(out/'panel-demo.gif',save_all=True,append_images=frames[1:],duration=dur,loop=0,optimize=True,disposal=2)
    # Vector PDF rendering from the actual CAD model, outside the GIF.
    doc=docs[3];b=pymupdf.PyMuPdfBackend();cfg=Configuration(background_policy=BackgroundPolicy.WHITE,color_policy=ColorPolicy.COLOR_SWAP_BW);Frontend(RenderContext(doc),b,config=cfg).draw_layout(doc.modelspace())
    page=layout.Page(297,420,units=layout.Units.mm,margins=layout.Margins(10,10,10,10));(root/'panel-review.pdf').write_bytes(b.get_pdf_bytes(page,render_box=BoundingBox2d([(-50,-45),(620,740)])))
    print('Rendered',len(frames),'frames;',ops,'typed operations;',checks,'readback checks;',count,'components')
if __name__=='__main__':main()
