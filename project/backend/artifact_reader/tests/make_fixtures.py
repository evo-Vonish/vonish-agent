"""用 python-pptx 生成可造的测试 pptx：t01/t03/t05/t06/t07。

t04(动画)/t08(媒体)/t09(SmartArt/公式)/t10(未知) 需真实 PowerPoint 另存——python-pptx
写不出，作测试缺口处理（解析路径代码仍实现）。

运行：cd project/backend && PYTHONPATH=. .venv/Scripts/python.exe -m artifact_reader.tests.make_fixtures
"""
from __future__ import annotations

import os

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Emu, Inches, Pt

FILES_DIR = os.path.join(os.path.dirname(__file__), "files")


def _blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def make_t01_simple_text(path):
    prs = Presentation()
    for i, (title, body) in enumerate([
        ("项目总览", "第一页正文内容"),
        ("季度收入", "第二页正文内容"),
        ("流程与展望", "第三页正文内容"),
    ]):
        slide = prs.slides.add_slide(prs.slide_layouts[1])  # Title and Content
        slide.shapes.title.text = title
        try:
            slide.placeholders[1].text = body
        except Exception:
            pass
    prs.save(path)


def make_t03_chart_table(path):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # Title Only
    slide.shapes.title.text = "季度收入"

    # 柱状图
    chart_data = CategoryChartData()
    chart_data.categories = ["Q1", "Q2", "Q3", "Q4"]
    chart_data.add_series("收入(万元)", (120.0, 180.0, 240.0, 310.0))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,
                           Inches(0.5), Inches(2), Inches(4), Inches(3), chart_data)

    # 折线图
    line_data = CategoryChartData()
    line_data.categories = ["Q1", "Q2", "Q3", "Q4"]
    line_data.add_series("利润", (20.0, 35.0, 50.0, 80.0))
    slide.shapes.add_chart(XL_CHART_TYPE.LINE,
                           Inches(5), Inches(2), Inches(4), Inches(3), line_data)

    # 表格（含合并单元格）
    rows, cols = 3, 2
    gf = slide.shapes.add_table(rows, cols, Inches(0.5), Inches(5.2), Inches(4), Inches(1.5))
    table = gf.table
    table.cell(0, 0).text = "季度"
    table.cell(0, 1).text = "收入"
    table.cell(1, 0).text = "Q3"
    table.cell(1, 1).text = "240"
    table.cell(2, 0).text = "Q4"
    table.cell(2, 1).text = "310"
    # 合并第一行两列
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(0, 0).text = "季度汇总"
    prs.save(path)


def make_t05_speaker_notes(path):
    prs = Presentation()
    notes_texts = ["第一页备注：开场白。", "第二页备注：重点讲收入。", "第三页备注：收尾。"]
    for i, nt in enumerate(notes_texts):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "第%d页" % (i + 1)
        slide.notes_slide.notes_text_frame.text = nt
    prs.save(path)


def make_t06_group_shapes(path):
    """嵌套 group（group 内含 group）。python-pptx 无 add_group_shape 高层 API，
    用底层 spTree 构造一个 grpSp，内含一个 sp 和一个嵌套 grpSp。"""
    from pptx.oxml.ns import qn
    from lxml import etree
    prs = Presentation()
    slide = _blank(prs)
    sptree = slide.shapes._spTree

    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"

    grp_xml = """
    <p:grpSp xmlns:p="{p}" xmlns:a="{a}">
      <p:nvGrpSpPr>
        <p:cNvPr id="10" name="OuterGroup"/>
        <p:cNvGrpSpPr/>
        <p:nvPr/>
      </p:nvGrpSpPr>
      <p:grpSpPr>
        <a:xfrm>
          <a:off x="1000000" y="1000000"/>
          <a:ext cx="4000000" cy="3000000"/>
          <a:chOff x="0" y="0"/>
          <a:chExt cx="4000000" cy="3000000"/>
        </a:xfrm>
      </p:grpSpPr>
      <p:sp>
        <p:nvSpPr>
          <p:cNvPr id="11" name="InnerRect"/>
          <p:cNvSpPr/>
          <p:nvPr/>
        </p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="100000" y="100000"/><a:ext cx="1000000" cy="1000000"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
        </p:spPr>
        <p:txBody>
          <a:bodyPr/><a:p><a:r><a:t>内层文本</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
      <p:grpSp>
        <p:nvGrpSpPr>
          <p:cNvPr id="12" name="NestedGroup"/>
          <p:cNvGrpSpPr/>
          <p:nvPr/>
        </p:nvGrpSpPr>
        <p:grpSpPr>
          <a:xfrm>
            <a:off x="2000000" y="100000"/>
            <a:ext cx="1500000" cy="1500000"/>
            <a:chOff x="0" y="0"/>
            <a:chExt cx="1500000" cy="1500000"/>
          </a:xfrm>
        </p:grpSpPr>
        <p:sp>
          <p:nvSpPr>
            <p:cNvPr id="13" name="DeepRect"/>
            <p:cNvSpPr/>
            <p:nvPr/>
          </p:nvSpPr>
          <p:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="500000" cy="500000"/></a:xfrm>
            <a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom>
          </p:spPr>
          <p:txBody><a:bodyPr/><a:p><a:r><a:t>最深层</a:t></a:r></a:p></p:txBody>
        </p:sp>
      </p:grpSp>
    </p:grpSp>
    """.format(p=p, a=a)
    grp = etree.fromstring(grp_xml)
    sptree.append(grp)
    prs.save(path)


def make_t07_transition(path):
    """每页不同切换效果。python-pptx 无 transition API，注入 <p:transition> 子元素。"""
    from lxml import etree
    prs = Presentation()
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    transitions = ["fade", "push", "wipe"]
    for i, t in enumerate(transitions):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "切换页%d" % (i + 1)
        sld = slide._element  # p:sld
        trans = etree.SubElement(sld, "{%s}transition" % p)
        trans.set("spd", "med")
        trans.set("advClick", "1")
        etree.SubElement(trans, "{%s}%s" % (p, t))
        # transition 须在 cSld 之后、timing/clrMapOvr 之前；append 到末尾 PowerPoint 仍可读，
        # schema 顺序对解析无影响（我们按子元素名取 type）。
    prs.save(path)


def main():
    os.makedirs(FILES_DIR, exist_ok=True)
    make_t01_simple_text(os.path.join(FILES_DIR, "t01_simple_text.pptx"))
    make_t03_chart_table(os.path.join(FILES_DIR, "t03_chart_table.pptx"))
    make_t05_speaker_notes(os.path.join(FILES_DIR, "t05_speaker_notes.pptx"))
    make_t06_group_shapes(os.path.join(FILES_DIR, "t06_group_shapes.pptx"))
    make_t07_transition(os.path.join(FILES_DIR, "t07_transition.pptx"))
    print("fixtures written to", FILES_DIR)
    print(sorted(os.listdir(FILES_DIR)))


if __name__ == "__main__":
    main()
