"""Native paper-space subset: bound rectangular frame, rotation, candidate PDF media."""
from __future__ import annotations

import math

from ezdxf.lldxf.tagwriter import TagCollector

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.operations import (
    PDF_DEVICES,
    PDF_FULL_BLEED_MEDIA,
    PDF_SCALES,
    PDF_STYLES,
    SetPageSetup,
    SetViewportFrame,
)

LOCK = 0x4000
FRAME = {"center", "width", "height", "view_center_point", "view_height"}
# Canonical/command names and sizes observed in AutoCAD 2021. Runtime
# discovery also requires the exact command name to be available.
PDF_MEDIA = {
    "ISO_full_bleed_A3_(420.00_x_297.00_MM)": ("ISO full bleed A3 (420.00 x 297.00 MM)", 420., 297.),
    "ISO_full_bleed_A4_(297.00_x_210.00_MM)": ("ISO full bleed A4 (297.00 x 210.00 MM)", 297., 210.),
}


def requested_media(page):
    if page is None or page.papel is None:
        return None
    if page.papel not in PDF_FULL_BLEED_MEDIA:
        unsupported("PDF medium not certified")
    return PDF_MEDIA[page.papel]


def variant(page):
    return page is not None and any(v is not None for v in
                                    (page.dispositivo, page.estilo, page.escala, page.plot_offset))


def setup_values(paper, page):
    d = paper.dxf
    device = page.dispositivo if page and page.dispositivo is not None else d.plot_configuration_file
    style = page.estilo if page and page.estilo is not None else d.current_style_sheet
    require(d.scale_numerator > 0 and d.scale_denominator > 0, "invalid plot scale")
    scale = (1 / int(page.escala.split(":")[1]) if page and page.escala is not None
             else d.scale_numerator / d.scale_denominator)
    offset = (tuple(page.plot_offset) if page and page.plot_offset is not None
              else (d.plot_origin_x_offset, d.plot_origin_y_offset))
    return device, style, scale, offset


def rotation_for(paper, page):
    return page.plot_rotation if page and page.plot_rotation is not None else int(paper.dxf.plot_rotation)*90



def require(ok, message):
    if not ok:
        raise CadError(CadErrorCode.VALIDATION_FAILED, message)


def unsupported(message):
    raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, message)


def close(a, b):
    if isinstance(a, (int, float)):
        return math.isclose(a, b, abs_tol=1e-6, rel_tol=0)
    return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))


def main(layout):
    candidates = [e for e in layout.viewports() if e.dxf.id == e.dxf.status == 1]
    require(len(candidates) <= 1, "ambiguous primary")
    return candidates[0] if candidates else None


def active(doc):
    names = [l.name for l in doc.layouts if l.name != "Model" and main(l) is not None]
    require(len(names) <= 1, "ambiguous active layout")
    return names[0] if names else None


def is_layout_plan(plan):
    return any(isinstance(op, (SetViewportFrame, SetPageSetup)) for op in plan.ops)


def bind(doc, plan):
    """Bind a layout-only plan to the exact exported source revision."""
    if plan.units != "mm" or any(not isinstance(op, (SetViewportFrame, SetPageSetup)) for op in plan.ops):
        unsupported("native layout plan must be separate and in mm")
    frames = [op for op in plan.ops if isinstance(op, SetViewportFrame)]
    pages = [op for op in plan.ops if isinstance(op, SetPageSetup)]
    if len(frames) > 1 or len(pages) > 1 or len({op.layout for op in plan.ops}) != 1:
        unsupported("one layout, one frame and one page operation per plan")
    layout = plan.ops[0].layout
    require(layout != "Model" and layout in doc.layout_names() and doc.header.get("$INSUNITS") == 4,
            "paper layout in mm required")
    paper = doc.layouts.get(layout)
    from autocad_agentico.services.native_dimension_review import certified_existing_handles
    from autocad_agentico.services.replica import SUPPORTED, _has_reactors

    dimensions = certified_existing_handles(doc)
    for block in doc.blocks:
        require(not block.block.dxf.get("flags", 0) & 12, "XREF not certified for layout plan")
        for entity in block:
            require(entity.dxftype() in SUPPORTED | {"VIEWPORT"} and
                    (not entity.xdata or (block.name.casefold() == "*model_space" and
                     entity.dxftype() == "DIMENSION" and entity.dxf.handle in dimensions))
                    and not entity.has_extension_dict and not _has_reactors(entity),
                    "opaque or specialized drawing outside layout plan scope")
            if entity.dxftype() == "INSERT":
                for child in entity.attribs:
                    require(not child.xdata and not child.has_extension_dict and not _has_reactors(child),
                            "specialized attributes outside layout scope")
    require(paper.dxf.plot_configuration_file in PDF_DEVICES and
            bool(paper.dxf.paper_size) and bool(paper.dxf.current_style_sheet),
            "existing explicit PDF configuration required")
    frame = frames[0] if frames else None
    page = pages[0] if pages else None
    media = requested_media(page)
    if page:
        require(page.plot_rotation is not None or media is not None or variant(page), "page change required")
    if variant(page):
        if (frame is not None or media is not None or rotation_for(paper, page) != 0
                or paper.dxf.plot_rotation != 0
                or paper.dxf.paper_size != "ISO_full_bleed_A4_(297.00_x_210.00_MM)"
                or sum(v is not None for v in (page.dispositivo, page.estilo, page.escala, page.plot_offset)) != 1):
            unsupported("one standalone landscape A4 PDF setting per plan")
        if (page.dispositivo is not None and page.dispositivo not in PDF_DEVICES
                or page.estilo is not None and page.estilo not in PDF_STYLES
                or page.escala is not None and page.escala not in PDF_SCALES
                or page.plot_offset is not None and tuple(page.plot_offset) not in ((0., 0.), (5., 5.))):
            unsupported("PDF setting outside certified subset")
        d = paper.dxf
        require(d.plot_configuration_file in PDF_DEVICES and d.current_style_sheet in PDF_STYLES
                and d.plot_layout_flags in (672,688) and d.shade_plot_mode == 1
                and d.page_setup_name == "" and d.plot_view_name == ""
                and d.scale_numerator == 1 and d.scale_denominator in (1,2)
                and d.standard_scale_type == (16 if d.scale_denominator == 1 else 17)
                and (d.plot_origin_x_offset,d.plot_origin_y_offset) in ((0.,0.),(5.,5.))
                and close(d.paper_width,297.) and close(d.paper_height,210.)
                and not any((d.left_margin,d.right_margin,d.bottom_margin,d.top_margin)),
                "unsupported existing full bleed A4 PDF settings")
        for config in (setup_values(paper, None), setup_values(paper, page)):
            device, style, scale, offset = config
            require(sum((device != "DWG To PDF.pc3", style != "monochrome.ctb",
                         scale != 1., offset != (0.,0.))) <= 1, "combined PDF variants not certified")
    if media:
        if (frame is not None or rotation_for(paper, page) != 0 or paper.dxf.plot_rotation != 0
                or paper.dxf.paper_size not in PDF_MEDIA or paper.dxf.plot_configuration_file != "DWG To PDF.pc3"):
            unsupported("only standalone landscape A4/A3 PDF media changes certified")
        # The detailed plot command has been verified for this explicit
        # full-layout configuration only; do not reset other settings.
        require(paper.dxf.current_style_sheet.lower() == "monochrome.ctb" and
                paper.dxf.plot_layout_flags in (672,688) and
                paper.dxf.shade_plot_mode in (0,1) and
                paper.dxf.standard_scale_type == 16 and
                paper.dxf.page_setup_name == "" and
                paper.dxf.plot_view_name == "", "unsupported existing plot settings")
    e = None
    if frame:
        require(bool(frame.viewport_handle), "explicit viewport handle required")
        e = doc.entitydb.get(frame.viewport_handle.upper())
        require(e is not None and e.is_alive and e.dxftype() == "VIEWPORT" and
                e.dxf.handle in {v.dxf.handle for v in paper.viewports()[1:]}, "wrong layout/primary viewport")
        d = e.dxf
        require(d.id != 1 and d.status != 1, "primary viewport not editable")
        require(not e.xdata and not e.has_extension_dict and not e.get_reactors(), "specialized viewport")
        require(not d.flags & (0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x10000 | 0x20000)
                and not d.get("clipping_boundary_handle", None), "unsupported viewport flags")
        require(close(tuple(d.view_direction_vector), (0., 0., 1.)) and
                close(tuple(d.view_target_point), (0., 0., 0.)) and close(d.view_twist_angle, 0.)
                and close(d.center.z, 0.), "unsupported viewport geometry")
        layer = doc.layers.get(d.layer)
        require(not (layer.is_locked() or layer.is_frozen() or layer.is_off()), "protected viewport layer")
        require(d.width > 0 and d.height > 0 and d.view_height > 0, "invalid base geometry")
    # A plot of the entire paper layout must fit the effective paper, including
    # the requested viewport frame and paper-space entities (not the internal
    # primary viewport). Restrict the proof to explicit mm, 1:1 layout plotting.
    if paper.dxf.plot_type != 5 or paper.dxf.plot_paper_units != 1:
        unsupported("only complete layout plots in mm are certified")
    if not variant(page) and paper.dxf.scale_numerator != paper.dxf.scale_denominator:
        unsupported("only existing 1:1 plot scale certified")
    from ezdxf import bbox

    rotation = rotation_for(paper,page)
    w, h = media[1:] if media else (paper.dxf.paper_width, paper.dxf.paper_height)
    if rotation in (90, 270):
        w, h = h, w
    left, bottom = paper.dxf.left_margin, paper.dxf.bottom_margin
    right, top = paper.dxf.right_margin, paper.dxf.top_margin
    if media:
        left = bottom = right = top = 0.
    # AutoCAD paper coordinates originate at the printable lower-left plus
    # plot offsets. Nonzero offsets require a separate tested transform.
    _, _, scale, offset = setup_values(paper, page)
    if not variant(page) and offset != (0.,0.):
        unsupported("nonzero plot offset not certified")
    if rotation in (90, 270):
        left, bottom, right, top = bottom, right, top, left
    limits = w - left - right, h - bottom - top
    require(min(limits) > 0 and min(left,right,bottom,top) >= 0, "invalid printable area")
    for item in paper:
        if item.dxftype() == "VIEWPORT":
            if item.dxf.handle == paper.viewports()[0].dxf.handle:
                continue
            if e is not None and item.dxf.handle == e.dxf.handle:
                x, y = frame.center
                ww, hh = frame.width, frame.height
            else:
                x, y = item.dxf.center.x, item.dxf.center.y
                ww, hh = item.dxf.width, item.dxf.height
            lo, hi = (x-ww/2, y-hh/2), (x+ww/2, y+hh/2)
        else:
            extent = bbox.extents([item], fast=False)
            require(extent.has_data, "paper entity bounding box unavailable")
            lo, hi = extent.extmin, extent.extmax
        require(all(lo[i]*scale+offset[i] >= -1e-6 and
                    hi[i]*scale+offset[i] <= limits[i]+1e-6 for i in (0,1)),
                "paper content exceeds printable region: " + item.dxf.handle)
    return paper, e, frame, page


def _resize_commands(d, op, index, lisp):
    """Uniform SCALE or isolated edge STRETCH. Never select other entities."""
    n, pt, q = lisp._num, lisp._pt, lisp.lisp_string
    if math.isclose(op.width / d.width, op.height / d.height, rel_tol=1e-9, abs_tol=1e-9):
        return (f'(command "_.SCALE" e "" "_non" (cdr (assoc 10 d)) {n(op.width/d.width)}) '
                f'(command "_.MOVE" e "" "_non" (cdr (assoc 10 d)) "_non" {pt(op.center)}) ')
    # In paper WCS, stretch the right and top edges only. The crossing
    # selection is checked at runtime before invoking the same crossing.
    # If overlapping geometry or visibility prevents isolation, reject.
    cx, cy = d.center.x, d.center.y
    left, bottom = cx - d.width/2, cy - d.height/2
    width, height = d.width, d.height
    commands = []
    for axis, target in ((0, op.width), (1, op.height)):
        old = width if axis == 0 else height
        if close(old, target):
            continue
        epsilon = min(5., width/10, height/10)
        if axis == 0:
            corner1, corner2 = (left+width-epsilon,bottom-epsilon), (left+width+epsilon,bottom+height+epsilon)
            delta = (target-width,0.)
            width = target
        else:
            corner1, corner2 = (left-epsilon,bottom+height-epsilon), (left+width+epsilon,bottom+height+epsilon)
            delta = (0.,target-height)
            height = target
        center = (left+width/2,bottom+height/2)
        commands.append(
            f'(if (not *failed*) (progn (setq ss (ssget "_C" {pt(corner1)} {pt(corner2)})) '
            f'(if (and ss (= (sslength ss) 1) (= (hnd (ssname ss 0)) {q(d.handle)})) '
            f'(progn (command "_.STRETCH" "_C" "_non" {pt(corner1)} "_non" {pt(corner2)} "" '
            f'"_non" {pt((0.,0.))} "_non" {pt(delta)}) (setq d (entget e)) '
            f'(if (not (and (equal (cdr (assoc 40 d)) {n(width)} 0.000001) '
            f'(equal (cdr (assoc 41 d)) {n(height)} 0.000001) '
            f'(equal (cdr (assoc 10 d)) {pt(center)} 0.000001))) (bad {index} "stretch geometry mismatch"))) '
            f'(bad {index} "stretch crossing not isolated")))) ')
    commands.append(f'(if (not *failed*) (command "_.MOVE" e "" "_non" (cdr (assoc 10 (entget e))) "_non" {pt(op.center)})) ')
    return "".join(commands)


def media_inventory_script(layout, result, device="DWG To PDF.pc3"):
    from autocad_agentico.adapters import _lisp

    q = _lisp.lisp_string
    return "\n".join([_lisp.PRELUDE.rstrip(), f'(setq *out* (open {q(result)} "w"))',
        f'(setvar "CTAB" {q(layout)})',
        f'(command "_.-PLOT" "_Yes" {q(layout)} {q(device)} "?")',
        '(command)', '(rec (list "DONE"))', '(close *out*)', '(command "_.QUIT" "_Y")', ''])


def confirm_media(log, media):
    raw = log.read_bytes()
    text = raw.decode("utf-16-le" if raw.count(b"\x00") > len(raw)//10 else "utf-8", errors="replace")
    require("Available media sizes." in text and any(
        line.strip() == '"' + media[0] + '"' for line in text.splitlines()), "PDF medium unavailable")


def style_inventory_script(layout, result, device, media):
    from autocad_agentico.adapters import _lisp

    q = _lisp.lisp_string
    args = ("_.-PLOT","_Yes",layout,device,media[0],"_Millimeters","_Landscape",
            "_No","_Layout","1=1","0,0","_Yes","?")
    return "\n".join([_lisp.PRELUDE.rstrip(),f'(setq *out* (open {q(result)} "w"))',
        f'(setvar "CTAB" {q(layout)})',
        '(if (> (getvar "CVPORT") 1) (command "_.PSPACE"))',
        '(command '+" ".join(map(q,args))+')','(command)','(rec (list "DONE"))',
        '(close *out*)','(command "_.QUIT" "_Y")',''])


def confirm_style(log, style):
    raw = log.read_bytes()
    text = raw.decode("utf-16-le" if raw.count(b"\x00") > len(raw)//10 else "utf-8", errors="replace")
    require(any(line.strip().strip('"').casefold() == style.casefold() for line in text.splitlines()),
            "PDF plot style unavailable")


def _page_command(paper, op, i, result, lisp):
    q = lisp.lisp_string
    rotation = rotation_for(paper, op)//90
    media = requested_media(op)
    if variant(op):
        media = PDF_MEDIA[paper.dxf.paper_size]
    device, style, scale, offset = setup_values(paper, op)
    lookup = ('(setq ld (dictsearch (namedobjdict) "ACAD_LAYOUT")) '
              f'(setq ld (if ld (dictsearch (cdr (assoc -1 ld)) {q(op.layout)}) nil)) '
              '(setq le (if ld (cdr (assoc -1 ld)) nil) d (if le (entget le) nil)) ')
    prefix = ""
    if media:
        # Detailed -PLOT only targets a PDF file within the private job.
        # Save page settings, do not actually plot. Rotation is then
        # applied on the layout object with the separately verified path.
        from pathlib import Path

        target = Path(result).with_name("setup-only.pdf").as_posix()
        prefix = (f'(setvar "CTAB" {q(op.layout)}) '
                  '(if (> (getvar "CVPORT") 1) (command "_.PSPACE")) '
                  f'(command "_.-PLOT" "_Yes" {q(op.layout)} {q(device)} {q(media[0])} '
                  f'"_Millimeters" "_Landscape" "_No" "_Layout" {q("1="+str(int(1/scale)))} '
                  f'{q(",".join(format(x,"g") for x in offset))} "_Yes" {q(style)} '
                  f'"_Yes" "_No" "_No" "_No" {q(target)} "_Yes" "_No") '
                  f'(if (/= (logand (getvar "CMDACTIVE") 3) 0) (progn (command) (bad {i} "plot command incomplete"))) ')
    condition = f'(= (cdr (assoc 73 d)) {0 if media else paper.dxf.plot_rotation})'
    if media:
        condition += (f' (= (cdr (assoc 2 d)) {q(device)}) (= (cdr (assoc 4 d)) {q(op.papel or paper.dxf.paper_size)}) '
                      f'(equal (cdr (assoc 44 d)) {lisp._num(media[1])} 0.000001) '
                      f'(equal (cdr (assoc 45 d)) {lisp._num(media[2])} 0.000001)')
    return ('(progn ' + prefix + lookup +
            f'(if (and (not *failed*) d (assoc 73 d) {condition}) '
            f'(if (and (entmod (subst (cons 73 {rotation}) (assoc 73 d) d)) '
            f'(= (cdr (assoc 73 (entget le))) {rotation})) '
            f'(rec (list "OK" {i} (hnd le))) (bad {i} "page rotation rejected")) '
            f'(bad {i} "layout page precondition changed")))')

def script(doc, plan, result, save):
    from autocad_agentico.adapters import _lisp as lisp

    paper, entity, _frame, _page = bind(doc, plan)
    q, n, pt = lisp.lisp_string, lisp._num, lisp._pt
    lines = [lisp.PRELUDE.rstrip(), f'(setq *out* (open {q(result)} "w"))']
    for i, op in enumerate(plan.ops):
        if isinstance(op, SetViewportFrame):
            d = entity.dxf
            h = q(d.handle)
            locked = bool(d.flags & LOCK) if op.locked is None else op.locked
            body = (f'(progn (setvar "CTAB" {q(op.layout)}) '
                    '(if (> (getvar "CVPORT") 1) (command "_.PSPACE")) '
                    f'(setq e (handent {h}) d (if e (entget e) nil)) '
                    f'(if (and d (= (cdr (assoc 0 d)) "VIEWPORT") (= (cdr (assoc 410 d)) {q(op.layout)}) '
                    '(> (cdr (assoc 69 d)) 1) (= (getvar "WORLDUCS") 1) '
                    f'(equal (cdr (assoc 10 d)) {pt(d.center)} 0.000001) '
                    f'(equal (cdr (assoc 40 d)) {n(d.width)} 0.000001) '
                    f'(equal (cdr (assoc 41 d)) {n(d.height)} 0.000001) '
                    f'(equal (cdr (assoc 12 d)) {pt(d.view_center_point)} 0.000001) '
                    f'(equal (cdr (assoc 45 d)) {n(d.view_height)} 0.000001) (= (cdr (assoc 90 d)) {d.flags})) '
                    '(progn (command "_.MVIEW" "_Lock" "_Off" e "") '
                    + _resize_commands(d, op, i, lisp) +
                    '(if (not *failed*) (progn (command "_.MSPACE") (setvar "CVPORT" (cdr (assoc 69 (entget e)))) '
                    f'(if (/= (getvar "WORLDUCS") 1) (bad {i} "non-world UCS") '
                    f'(command "_.ZOOM" "_C" "_non" {pt(op.view_center)} {n(op.view_height)})) '
                    '(command "_.PSPACE") '
                    f'(command "_.MVIEW" "_Lock" {"_On" if locked else "_Off"!r} e ""))) '
                    '(setq d (entget e)) '
                    f'(if (and (not *failed*) (equal (cdr (assoc 10 d)) {pt(op.center)} 0.000001) '
                    f'(equal (cdr (assoc 40 d)) {n(op.width)} 0.000001) '
                    f'(equal (cdr (assoc 41 d)) {n(op.height)} 0.000001) '
                    f'(equal (cdr (assoc 12 d)) {pt(op.view_center)} 0.000001) '
                    f'(equal (cdr (assoc 45 d)) {n(op.view_height)} 0.000001) '
                    f'(= (logand {LOCK} (cdr (assoc 90 d))) {LOCK if locked else 0})) '
                    f'(rec (list "OK" {i} {h})) (bad {i} "frame/view differs after commands"))) '
                    f'(bad {i} "viewport precondition changed")))')
            # Lisp strings use double quotes.
            body = body.replace("'_On'", '"_On"').replace("'_Off'", '"_Off"')
        else:
            body = _page_command(paper, op, i, result, lisp)
        expression = lisp._guard(i, body)
        lisp._check_expression(expression)
        lines.append(lisp._wrap_expression(expression))
    lines += [f'(if (not *failed*) (progn (command "_.SAVEAS" "2018" {q(save)}) (rec (list "SAVED"))))',
              '(rec (list "DONE"))', '(close *out*)', '(command "_.QUIT" "_Y")', '']
    return "\n".join(lines)


def signature(e):
    return tuple((t.code, str(t.value)) for t in TagCollector.dxftags(e))


def signatures(space):
    return {e.dxf.handle: signature(e) for e in space}


def attrs(a, b, allowed, label):
    x, y = a.dxf.all_existing_dxf_attribs(), b.dxf.all_existing_dxf_attribs()
    diff = sorted(k for k in (set(x) | set(y)) - allowed if x.get(k) != y.get(k))
    require(not diff, f"{label}: changed fields {diff}")


def verify(before, after, plan):
    paper, e, frame, page = bind(before, plan)
    target = e.dxf.handle if e else None
    layout = paper.name
    require(before.header.get("$INSUNITS") == after.header.get("$INSUNITS") == 4, "units changed")
    require(set(before.layout_names()) == set(after.layout_names()), "layouts changed")
    require(signatures(before.modelspace()) == signatures(after.modelspace()), "model changed")
    for table in ("layers", "styles", "linetypes", "dimstyles"):
        require(signatures(getattr(before, table)) == signatures(getattr(after, table)), table + " changed")
    def blocks(doc):
        return {b.name: (signature(b.block), signatures(b)) for b in doc.blocks
                if not b.name.lower().startswith(("*model_space", "*paper_space"))}
    require(blocks(before) == blocks(after), "blocks changed")
    from autocad_agentico.services.native_dimension_review import certified_existing_handles

    require(certified_existing_handles(before) == certified_existing_handles(after), "certified dimensions changed")
    old_active, new_active = active(before), active(after)
    media = requested_media(page)
    require(new_active == (layout if frame or media or variant(page) else old_active), "unexpected active layout")
    runtime = []
    for name in before.layout_names():
        if name == "Model":
            continue
        a, b = before.layouts.get(name), after.layouts.get(name)
        activation = name == new_active and name != old_active
        deactivation = name == old_active and name != new_active
        allowed = {"extmin", "extmax"} if activation else set()
        if activation and a.dxf.get("ucs_type") == 1 and b.dxf.get("ucs_type") == 0:
            allowed.add("ucs_type")
        if page and name == layout:
            require(b.dxf.plot_rotation == rotation_for(a,page) // 90, "rotation differs")
            allowed.add("plot_rotation")
            if media:
                expected = {"paper_size":page.papel,"paper_width":media[1],"paper_height":media[2],
                            "left_margin":0.,"right_margin":0.,"bottom_margin":0.,"top_margin":0.,
                            "plot_layout_flags":a.dxf.plot_layout_flags | 16,"shade_plot_mode":1,
                            "limmin":(0.,0.,0.),"limmax":(media[1],media[2],0.)}
                for key,value in expected.items():
                    actual = getattr(b.dxf,key)
                    require(actual == value if isinstance(value,str) else close(actual,value),
                            "media-derived field differs: " + key)
                allowed.update(expected)
            if variant(page):
                device, style, scale, offset = setup_values(a,page)
                expected = {"plot_configuration_file":device,"current_style_sheet":style,
                            "scale_numerator":1.,"scale_denominator":1/scale,
                            "unit_factor":scale,"standard_scale_type":16 if scale==1 else 17,
                            "plot_origin_x_offset":offset[0],"plot_origin_y_offset":offset[1],
                            "limmin":(-offset[0]/scale,-offset[1]/scale,0.),
                            "limmax":((a.dxf.paper_width-offset[0])/scale,(a.dxf.paper_height-offset[1])/scale,0.)}
                for key,value in expected.items():
                    actual=getattr(b.dxf,key)
                    require(actual == value if isinstance(value,str) else close(actual,value),
                            "PDF setting differs: "+key)
                allowed.update(expected)
        attrs(a.dxf_layout, b.dxf_layout, allowed, name)
        aa, bb = {v.dxf.handle: v for v in a}, {v.dxf.handle: v for v in b}
        require(set(aa) == set(bb), name + " entities changed")
        for h, v in aa.items():
            w = bb[h]
            require(v.dxftype() == w.dxftype(), "entity type changed")
            if v.dxftype() != "VIEWPORT":
                require(signature(v) == signature(w), "paper content changed: " + h)
                continue
            allowed = set()
            if activation or deactivation:
                require((v.dxf.id == v.dxf.status == 0 and w.dxf.id == w.dxf.status > 0)
                        if activation else (v.dxf.id == v.dxf.status > 0 and w.dxf.id == w.dxf.status == 0),
                        "unexpected runtime IDs")
                allowed.update(("id", "status"))
                runtime.append((name, h, "activation"))
            if activation and main(b) is not None and main(b).dxf.handle == h:
                require(a.viewports()[0].dxf.handle == h and min(w.dxf.width,w.dxf.height,w.dxf.view_height)>0,
                        "primary identity or geometry invalid")
                allowed.update(FRAME)
                runtime.append((name, h, "primary regenerated"))
            if variant(page) and name == layout and main(b) is not None and main(b).dxf.handle == h:
                require(a.viewports()[0].dxf.handle == h, "primary identity changed")
                if any(not close(getattr(v.dxf,k),getattr(w.dxf,k)) for k in FRAME):
                    lo, hi = b.dxf.limmin, b.dxf.limmax
                    center = ((lo.x+hi.x)/2,(lo.y+hi.y)/2,0.)
                    height = (hi.y-lo.y)*1.058
                    require(close(w.dxf.center,center) and close(w.dxf.view_center_point,center)
                            and close(w.dxf.height,height) and close(w.dxf.view_height,height)
                            and close(w.dxf.width/w.dxf.height,v.dxf.width/v.dxf.height),
                            "unexpected primary viewport regeneration")
                    allowed.update(FRAME)
                    runtime.append((name,h,"PDF primary regenerated"))
            style = w.dxf.get("visual_style_handle", None)
            if activation and not v.dxf.get("visual_style_handle", None) and style:
                obj = after.entitydb.get(style)
                require(obj is not None and obj.dxftype() == "VISUALSTYLE" and
                        obj.dxf.get("description", "").replace(" ", "").casefold() == "2dwireframe",
                        "unexpected visual style")
                allowed.add("visual_style_handle")
            if h == target:
                expected = {"center": (*frame.center, 0.), "width": frame.width, "height": frame.height,
                            "view_center_point": (*frame.view_center, 0.), "view_height": frame.view_height}
                require(all(close(getattr(w.dxf,k), value) for k,value in expected.items()), "target frame differs")
                flags = v.dxf.flags if frame.locked is None else ((v.dxf.flags & ~LOCK) | (LOCK if frame.locked else 0))
                require(w.dxf.flags == flags, "target lock or flags differ")
                allowed.update(FRAME | {"flags"})
            attrs(v, w, allowed, name + "/" + h)
            require(not v.xdata and not w.xdata and not v.has_extension_dict and not w.has_extension_dict and
                    v.get_reactors() == w.get_reactors(), "opaque viewport data")
    return {"layout": layout, "handle": target, "runtime_changes": runtime,
            "viewport_scale": frame.height / frame.view_height if frame else None,
            "rotation": after.layouts.get(layout).dxf.plot_rotation * 90}
