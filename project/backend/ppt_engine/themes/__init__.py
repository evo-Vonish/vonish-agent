"""Built-in theme library for the PPT engine.

Each theme is a complete, self-consistent design system: colour tokens,
font stack, spacing, typography and content constraints. The agent only
references a theme by id; it never picks raw colours or fonts.
"""
from __future__ import annotations

from ..schema import (
    ContentConstraints,
    FontStack,
    LayoutRules,
    SafeMargin,
    Theme,
    ThemeTokens,
    TypographyRules,
)

_CN = '"Noto Sans SC", "PingFang SC", "Microsoft YaHei"'
_INTER = '"Inter", "SF Pro Display", "Helvetica Neue"'
_SERIF = '"Source Han Serif SC", "Songti SC", "Georgia"'
_CODE = '"JetBrains Mono", "Fira Code", "Consolas"'


def _theme(**kw) -> Theme:
    return Theme(**kw)


TECH_DARK = _theme(
    theme_id="tech-dark",
    name="科技黑 Tech Dark",
    family="base",
    mode="dark",
    description="Deep navy background with electric accents — technical architecture & product demos.",
    tokens=ThemeTokens(
        background="#0A0E1A", surface="#141B2D", surfaceElevated="#1E2640",
        primary="#3B82F6", accent="#22D3EE", accentSecondary="#A78BFA",
        text="#F1F5F9", textMuted="#94A3B8", textInverse="#0F172A",
        border="#334155", borderSubtle="#1E293B",
        warning="#F59E0B", success="#10B981", error="#EF4444",
        chart=["#3B82F6", "#22D3EE", "#A78BFA", "#F472B6", "#34D399", "#FBBF24"],
    ),
    fonts=FontStack(headingChinese=_CN, headingEnglish=_INTER, bodyChinese=_CN,
                    bodyEnglish=_INTER, code=_CODE),
)

ACADEMIC_WHITE = _theme(
    theme_id="academic-white",
    name="学术白 Academic White",
    family="base",
    mode="light",
    description="Clean white with deep blue headings — academic defenses & formal reports.",
    tokens=ThemeTokens(
        background="#FFFFFF", surface="#F4F6FA", surfaceElevated="#EAEEF6",
        primary="#1A365D", accent="#9B2C2C", accentSecondary="#2C5282",
        text="#1A202C", textMuted="#5A667A", textInverse="#FFFFFF",
        border="#CBD5E0", borderSubtle="#E2E8F0",
        warning="#B7791F", success="#276749", error="#9B2C2C",
        chart=["#1A365D", "#2C5282", "#9B2C2C", "#2F855A", "#6B46C1", "#B7791F"],
    ),
    fonts=FontStack(headingChinese=_SERIF, headingEnglish='"Georgia", "Times New Roman"',
                    bodyChinese=_CN, bodyEnglish=_INTER, code=_CODE),
    typography=TypographyRules(titleSize=32, subtitleSize=20, bodySize=18, captionSize=14,
                               minBodySize=14, minTitleSize=24, maxTitleSize=40, headingBold=True),
)

BUSINESS_BLUEGRAY = _theme(
    theme_id="business-bluegray",
    name="商业蓝灰 Business Blue-Gray",
    family="base",
    mode="light",
    description="Professional blue-gray — pitch decks, business reviews, strategy.",
    tokens=ThemeTokens(
        background="#F7F9FC", surface="#FFFFFF", surfaceElevated="#EEF2F8",
        primary="#1E3A5F", accent="#C9A227", accentSecondary="#4A6FA5",
        text="#1A2433", textMuted="#5B6B82", textInverse="#FFFFFF",
        border="#D2DAE6", borderSubtle="#E6EBF2",
        warning="#C05621", success="#2F855A", error="#C53030",
        chart=["#1E3A5F", "#4A6FA5", "#C9A227", "#2F855A", "#805AD5", "#DD6B20"],
    ),
    fonts=FontStack(headingChinese=_CN, headingEnglish=_INTER, bodyChinese=_CN,
                    bodyEnglish=_INTER, code=_CODE),
)

VONISH_AGENT = _theme(
    theme_id="vonish-agent",
    name="VonishAgent 品牌",
    family="brand",
    mode="dark",
    description="VonishAgent brand — indigo + cyan on deep space navy.",
    tokens=ThemeTokens(
        background="#0A0E1A", surface="#141B2D", surfaceElevated="#1E2640",
        primary="#6366F1", accent="#22D3EE", accentSecondary="#A78BFA",
        text="#F1F5F9", textMuted="#94A3B8", textInverse="#0F172A",
        border="#334155", borderSubtle="#1E293B",
        warning="#F59E0B", success="#10B981", error="#EF4444",
        chart=["#6366F1", "#22D3EE", "#A78BFA", "#F472B6", "#34D399", "#FBBF24"],
    ),
    fonts=FontStack(headingChinese=_CN, headingEnglish=_INTER, bodyChinese=_CN,
                    bodyEnglish=_INTER, code=_CODE),
)

VONISH_OCR = _theme(
    theme_id="vonish-ocr",
    name="VonishOCR 品牌",
    family="brand",
    mode="dark",
    description="VonishOCR brand — teal + amber on charcoal.",
    tokens=ThemeTokens(
        background="#0B1014", surface="#12191F", surfaceElevated="#1B252D",
        primary="#14B8A6", accent="#F59E0B", accentSecondary="#38BDF8",
        text="#ECFEFF", textMuted="#8CA3AD", textInverse="#06121A",
        border="#27343D", borderSubtle="#1A242B",
        warning="#FBBF24", success="#34D399", error="#F87171",
        chart=["#14B8A6", "#F59E0B", "#38BDF8", "#A3E635", "#FB7185", "#C084FC"],
    ),
    fonts=FontStack(headingChinese=_CN, headingEnglish=_INTER, bodyChinese=_CN,
                    bodyEnglish=_INTER, code=_CODE),
)


IVORY_LOOKBOOK = _theme(
    theme_id='ivory-lookbook',
    name='象牙画册 Ivory Lookbook',
    family='base',
    mode='light',
    description='暖白纸张底 + 靛蓝墨水标题 + 赤陶橙点睛的高定画册风格。大留白、极小圆角近直角、几乎无阴影,靠hairline分割线与网格建立层级,像时尚lookbook或建筑画册的内页排版。',
    tokens=ThemeTokens(
        background='#F7F3EC',
        surface='#FDFBF7',
        surfaceElevated='#FFFFFF',
        primary='#26314F',
        accent='#C1502E',
        accentSecondary='#8A6A3B',
        text='#211D18',
        textMuted='#6B6259',
        textInverse='#FDFBF7',
        border='#DDD3C2',
        borderSubtle='#E9E2D5',
        warning='#A9660F',
        success='#3D6B4F',
        error='#AA3626',
        chart=['#26314F', '#C1502E', '#3D7A8A', '#8A6A3B', '#5E7A4C', '#8E5A8C', '#B08A2E', '#5C4A6B'],
    ),
    fonts=FontStack(headingChinese="'Noto Serif SC', 'Source Han Serif SC', 'STSong', serif", headingEnglish="'Georgia', 'Noto Serif SC', 'Times New Roman', serif",
                    bodyChinese="'Source Han Sans SC', 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif", bodyEnglish="'Inter', 'Source Han Sans SC', 'Helvetica Neue', sans-serif", code="'JetBrains Mono', 'Fira Code', 'SF Mono', monospace"),
    typography=TypographyRules(titleSize=56, subtitleSize=26, bodySize=17, captionSize=13, minBodySize=15, minTitleSize=32, maxTitleSize=72, lineHeight=1.5, headingBold=False),
    layout_rules=LayoutRules(safeMargin=SafeMargin(top=0.12, right=0.1, bottom=0.1, left=0.1), cardRadius=2, shadowIntensity='none'),
)

NOIR_ATELIER = _theme(
    theme_id='noir-atelier',
    name='暗场秀场 Noir Atelier',
    family='base',
    mode='dark',
    description='暖炭黑背景 + 反白印刷标题 + 香槟金/陶土红点睛的时装秀场暗场风格。同一编辑风家族的深色分支:留白与hairline结构保留,底色反转为暗场,营造秀场暗场打光般的戏剧感。',
    tokens=ThemeTokens(
        background='#171512',
        surface='#1E1C18',
        surfaceElevated='#26231E',
        primary='#F2EEE4',
        accent='#C9A24B',
        accentSecondary='#B85C3E',
        text='#F2EEE4',
        textMuted='#A79E90',
        textInverse='#171512',
        border='#3A362E',
        borderSubtle='#2A2721',
        warning='#D6A24C',
        success='#6B9A79',
        error='#C97158',
        chart=['#F2EEE4', '#C9A24B', '#7FB0C2', '#B85C3E', '#8FAE7C', '#C79FC9', '#6E93BE', '#A98F6B'],
    ),
    fonts=FontStack(headingChinese="'Noto Serif SC Light', 'Source Han Serif SC', 'STSong', serif", headingEnglish="'Times New Roman', 'Georgia', 'Noto Serif SC', serif",
                    bodyChinese="'Source Han Sans SC', 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif", bodyEnglish="'Inter', 'Source Han Sans SC', 'Helvetica Neue', sans-serif", code="'JetBrains Mono', 'Fira Code', 'SF Mono', monospace"),
    typography=TypographyRules(titleSize=60, subtitleSize=27, bodySize=17, captionSize=13, minBodySize=15, minTitleSize=34, maxTitleSize=76, lineHeight=1.5, headingBold=False),
    layout_rules=LayoutRules(safeMargin=SafeMargin(top=0.12, right=0.1, bottom=0.1, left=0.1), cardRadius=2, shadowIntensity='none'),
)

DARK_NEON_AURORA_SIGNAL = _theme(
    theme_id='dark-neon-aurora-signal',
    name='极光信号 Aurora Signal',
    family='industry',
    mode='dark',
    description='深紫黑舞台底 + 品红/青绿/电紫三色极光强调,大留白低密度,像 AI 产品发布会主视觉页与开场/收尾大字报页。',
    tokens=ThemeTokens(
        background='#0B0714',
        surface='#150F24',
        surfaceElevated='#1E1533',
        primary='#FF3DAD',
        accent='#21F2C8',
        accentSecondary='#B98CFF',
        text='#F3EEFB',
        textMuted='#A79BC4',
        textInverse='#0B0714',
        border='#3A2E56',
        borderSubtle='#231A3B',
        warning='#FFC857',
        success='#39EF66',
        error='#FF5C7A',
        chart=['#FF3DAD', '#21F2C8', '#B98CFF', '#FFC857', '#39EF66', '#5B8CFF', '#FF6947', '#F06AF0'],
    ),
    fonts=FontStack(headingChinese='"Source Han Sans SC Heavy", "思源黑体", "PingFang SC", "Microsoft YaHei"', headingEnglish='"Inter", "Helvetica Neue", "Arial Black"',
                    bodyChinese='"Source Han Sans SC", "思源黑体", "PingFang SC", "Microsoft YaHei"', bodyEnglish='"Inter", "SF Pro Text", "Helvetica Neue"', code='"JetBrains Mono", "Fira Code", "Consolas"'),
    typography=TypographyRules(titleSize=76, subtitleSize=26, bodySize=19, captionSize=14, minBodySize=15, minTitleSize=34, maxTitleSize=88, lineHeight=1.4, headingBold=True),
    layout_rules=LayoutRules(safeMargin=SafeMargin(top=0.1, right=0.07, bottom=0.1, left=0.07), cardRadius=20, shadowIntensity='strong'),
)

MORANDI_TERRACOTTA = _theme(
    theme_id='morandi-terracotta',
    name='暖雾陶土 Morandi Terracotta',
    family='base',
    mode='light',
    description='柔雾米白底 + 低饱和陶土赭色主调,温润不刺眼,适合高端消费品牌、生活方式、室内设计类演示。',
    tokens=ThemeTokens(
        background='#FAF6F1',
        surface='#F3ECE3',
        surfaceElevated='#EBE1D4',
        primary='#B8794F',
        accent='#628578',
        accentSecondary='#9B7FA0',
        text='#3D352F',
        textMuted='#8A7460',
        textInverse='#FAF6F1',
        border='#D9CBB8',
        borderSubtle='#E7DDD0',
        warning='#B8935A',
        success='#6E8F6A',
        error='#B15C4A',
        chart=['#C08355', '#B99A5C', '#94A468', '#5E9483', '#6C9AAE', '#7E8DBE', '#A282B8', '#C2789C'],
    ),
    fonts=FontStack(headingChinese='"思源黑体 CN Medium", "Source Han Sans SC Medium", "PingFang SC", "Microsoft YaHei"', headingEnglish='"Poppins", "Optima", "Century Gothic", "Helvetica Neue"',
                    bodyChinese='"思源黑体 CN", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei"', bodyEnglish='"Poppins", "Helvetica Neue", "Arial"', code='"JetBrains Mono", "Fira Code", "Consolas"'),
    typography=TypographyRules(titleSize=34, subtitleSize=19, bodySize=17, captionSize=13, minBodySize=14, minTitleSize=24, maxTitleSize=46, lineHeight=1.5, headingBold=False),
    layout_rules=LayoutRules(safeMargin=SafeMargin(top=0.09, right=0.08, bottom=0.09, left=0.08), cardRadius=14, shadowIntensity='subtle'),
)

REGAL_BLUE_GOLD = _theme(
    theme_id='regal-blue-gold',
    name='尊蓝金 Regal Blue-Gold',
    family='industry',
    mode='light',
    description='暖米白纸感底 + 深靛蓝主色 + 哑光古董金强调色,私人银行/企业年报级别的沉稳华贵感;小圆角、单层轻阴影、大留白构成编辑风质感,与business-bluegray的冷蓝灰、明快商务感明显拉开。',
    tokens=ThemeTokens(
        background='#F7F4EC',
        surface='#FFFFFF',
        surfaceElevated='#EFE9DA',
        primary='#14274D',
        accent='#9C7A1E',
        accentSecondary='#9C4A2E',
        text='#1B2436',
        textMuted='#5B6478',
        textInverse='#FFFFFF',
        border='#D9D0BC',
        borderSubtle='#E7E1D2',
        warning='#B4761E',
        success='#2F6B5E',
        error='#8C3B3B',
        chart=['#14274D', '#9C7A1E', '#9C4A2E', '#2F6B5E', '#5B7FA6', '#7A5C2E', '#4C6B8A', '#8C3B3B', '#6E4A8A'],
    ),
    fonts=FontStack(headingChinese='"Source Han Sans SC Heavy", "思源黑体", "PingFang SC Semibold", "Microsoft YaHei"', headingEnglish='"Inter", "SF Pro Display", "Helvetica Neue"',
                    bodyChinese='"Source Han Sans SC", "思源黑体", "PingFang SC", "Microsoft YaHei"', bodyEnglish='"Inter", "SF Pro Text", "Helvetica Neue"', code='"JetBrains Mono", "Fira Code", "Consolas"'),
    typography=TypographyRules(titleSize=36, subtitleSize=22, bodySize=18, captionSize=14, minBodySize=14, minTitleSize=26, maxTitleSize=46, lineHeight=1.4, headingBold=True),
    layout_rules=LayoutRules(safeMargin=SafeMargin(top=0.09, right=0.07, bottom=0.09, left=0.07), cardRadius=4, shadowIntensity='subtle'),
)

MONO_BENTO_PAPER = _theme(
    theme_id='mono-bento-paper',
    name='纸感对比 Mono Bento Paper',
    family='base',
    mode='light',
    description='米白纸感背景+墨黑文字+单一朱红强调色,直角/极小圆角、无阴影、hairline分割线,强网格bento卡片——瑞士平面/编辑杂志式极简高对比。',
    tokens=ThemeTokens(
        background='#F7F5F0',
        surface='#FFFFFF',
        surfaceElevated='#EDEAE2',
        primary='#141210',
        accent='#CC3A17',
        accentSecondary='#5C5850',
        text='#141210',
        textMuted='#5C5850',
        textInverse='#FAF9F6',
        border='#D9D4C8',
        borderSubtle='#E8E4DA',
        warning='#8A5A0E',
        success='#1F7A4C',
        error='#B0272E',
        chart=['#873622', '#977B26', '#658722', '#269755', '#22877E', '#267197', '#3B2287', '#97265E'],
    ),
    fonts=FontStack(headingChinese='"思源黑体 Heavy", "Source Han Sans SC Heavy", "PingFang SC", "Microsoft YaHei"', headingEnglish='"Helvetica Neue", "Arial Black", "Inter", sans-serif',
                    bodyChinese='"思源黑体", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei"', bodyEnglish='"Inter", "Helvetica Neue", "Arial"', code='"JetBrains Mono", "Fira Code", "Consolas"'),
    typography=TypographyRules(titleSize=46, subtitleSize=22, bodySize=17, captionSize=13, minBodySize=14, minTitleSize=30, maxTitleSize=64, lineHeight=1.3, headingBold=False),
    layout_rules=LayoutRules(safeMargin=SafeMargin(top=0.09, right=0.07, bottom=0.09, left=0.07), cardRadius=2, shadowIntensity='none'),
)

MONO_BENTO_NOIR = _theme(
    theme_id='mono-bento-noir',
    name='暗黑对比 Mono Bento Noir',
    family='base',
    mode='dark',
    description='近黑背景(非纯黑)+象牙白文字+荧光柠檬黄绿强调色,直角/极小圆角、硬边框无阴影、强网格bento卡片——硬朗瑞士海报式暗黑极简高对比。',
    tokens=ThemeTokens(
        background='#111111',
        surface='#1B1B1A',
        surfaceElevated='#242422',
        primary='#F5F4F0',
        accent='#E6FF3C',
        accentSecondary='#9A9992',
        text='#F5F4F0',
        textMuted='#9A9992',
        textInverse='#111111',
        border='#3A3A38',
        borderSubtle='#242422',
        warning='#F5C284',
        success='#71F4A8',
        error='#F59B84',
        chart=['#E7F76E', '#F59B84', '#71DEF4', '#F584BD', '#71F4A8', '#F5C284', '#9471F4', '#849DF5'],
    ),
    fonts=FontStack(headingChinese='"思源黑体 Heavy", "Source Han Sans SC Heavy", "PingFang SC", "Microsoft YaHei"', headingEnglish='"Helvetica Neue", "Arial Black", "Inter", sans-serif',
                    bodyChinese='"思源黑体", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei"', bodyEnglish='"Inter", "Helvetica Neue", "Arial"', code='"JetBrains Mono", "Fira Code", "Consolas"'),
    typography=TypographyRules(titleSize=50, subtitleSize=22, bodySize=17, captionSize=13, minBodySize=14, minTitleSize=32, maxTitleSize=68, lineHeight=1.28, headingBold=True),
    layout_rules=LayoutRules(safeMargin=SafeMargin(top=0.08, right=0.06, bottom=0.08, left=0.06), cardRadius=0, shadowIntensity='none'),
)


BUILTIN_THEMES: dict[str, Theme] = {
    t.theme_id: t
    for t in (
        TECH_DARK, ACADEMIC_WHITE, BUSINESS_BLUEGRAY, VONISH_AGENT, VONISH_OCR,
        IVORY_LOOKBOOK, NOIR_ATELIER, DARK_NEON_AURORA_SIGNAL, MORANDI_TERRACOTTA, REGAL_BLUE_GOLD, MONO_BENTO_PAPER, MONO_BENTO_NOIR,
    )
}

DEFAULT_THEME_ID = "tech-dark"
