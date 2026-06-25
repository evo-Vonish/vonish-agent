/**
 * SoMMarker.ts
 * Set-of-Mark 标注生成器
 *
 * 功能：
 * - 读取浏览器原始截图（JPEG）
 * - 在可交互元素的 bbox 中心叠加数字标记 m{index}
 * - 使用 sharp + SVG overlay 实现，无需额外依赖
 * - 输出 som_<original_filename>.jpg，返回 somScreenshotRef
 */

import { readFile } from 'fs/promises';
import { join, dirname, basename } from 'path';
import { createHash } from 'crypto';
import sharp from 'sharp';
import type { InteractiveElement } from './A11ySnapshotBuilder';

// =============================================================================
// 类型定义
// =============================================================================

/** SoM 标注结果 */
export interface SoMResult {
  /** 截图引用 ID（哈希形式） */
  somScreenshotRef: string;
  /** 标注后图片的绝对路径 */
  filePath: string;
  /** 实际绘制的标记数量 */
  markCount: number;
  /** 标注后文件名 */
  filename: string;
}

/** 单个标记的绘制参数 */
interface MarkSpec {
  x: number;
  y: number;
  label: string;
  color: string;
}

// =============================================================================
// 颜色配置
// =============================================================================

/**
 * 高对比度标记配色（共 10 组循环使用）
 * 每组包含：圆点填充色、圆点描边色
 * 文字统一使用白色填充 + 深色描边以保证任何背景可见
 */
const MARK_COLORS: Array<{ fill: string; stroke: string }> = [
  { fill: '#ef4444', stroke: '#ffffff' }, // red
  { fill: '#f59e0b', stroke: '#ffffff' }, // amber
  { fill: '#10b981', stroke: '#ffffff' }, // emerald
  { fill: '#3b82f6', stroke: '#ffffff' }, // blue
  { fill: '#8b5cf6', stroke: '#ffffff' }, // violet
  { fill: '#ec4899', stroke: '#ffffff' }, // pink
  { fill: '#06b6d4', stroke: '#ffffff' }, // cyan
  { fill: '#f97316', stroke: '#ffffff' }, // orange
  { fill: '#6366f1', stroke: '#ffffff' }, // indigo
  { fill: '#14b8a6', stroke: '#ffffff' }, // teal
];

/** 标记样式常量 */
const MARK_STYLE = {
  /** 圆点半径 */
  circleRadius: 10,
  /** 圆点描边宽度 */
  circleStrokeWidth: 2,
  /** 文字大小（px） */
  fontSize: 12,
  /** 文字偏移（圆点右侧） */
  textOffsetX: 14,
  /** 文字垂直修正（视觉居中） */
  textOffsetY: 4,
  /** 文字描边宽度 */
  textStrokeWidth: 3,
};

// =============================================================================
// SoMMarker 类
// =============================================================================

/**
 * Set-of-Mark 标注器
 *
 * 职责：
 * - 为浏览器截图叠加可交互元素编号标记
 * - 标记格式：m1, m2, m3...，对应元素的 internalIndex
 * - 高对比度配色，确保在各种页面背景下均清晰可见
 * - 使用 sharp composite + SVG overlay，保持单一依赖
 */
export class SoMMarker {
  /**
   * 生成 SoM 标注图
   *
   * @param originalPath - 原始截图文件的绝对路径
   * @param elements - 可交互元素列表（来自 A11ySnapshotBuilder）
   * @returns SoMResult 包含新的 ref、路径和标记数量
   */
  async mark(originalPath: string, elements: InteractiveElement[]): Promise<SoMResult> {
    // 读取原始图片并获取尺寸
    const originalBuffer = await readFile(originalPath);
    const metadata = await sharp(originalBuffer).metadata();
    const imgWidth = metadata.width ?? 0;
    const imgHeight = metadata.height ?? 0;

    if (imgWidth === 0 || imgHeight === 0) {
      throw new Error(`SoMMarker: 无法读取图片尺寸: ${originalPath}`);
    }

    // 构造标记列表（过滤不可见/无尺寸/越界元素）
    const marks = this.buildMarks(elements, imgWidth, imgHeight);

    // 生成覆盖用 SVG
    const svgOverlay = this.buildSvgOverlay(imgWidth, imgHeight, marks);

    // 输出路径：som_<original_filename>.jpg
    const dir = dirname(originalPath);
    const base = basename(originalPath);
    const somFilename = `som_${base}`;
    const somFilePath = join(dir, somFilename);

    // 使用 sharp 将 SVG overlay 合成到原图上
    await sharp(originalBuffer)
      .composite([
        {
          input: Buffer.from(svgOverlay, 'utf-8'),
          blend: 'over',
        },
      ])
      .jpeg({ quality: 85, progressive: true })
      .toFile(somFilePath);

    const somScreenshotRef = this.generateRef(somFilePath);

    return {
      somScreenshotRef,
      filePath: somFilePath,
      markCount: marks.length,
      filename: somFilename,
    };
  }

  // ---------------------------------------------------------------------------
  // 内部辅助方法
  // ---------------------------------------------------------------------------

  /**
   * 根据元素列表构造可绘制标记
   *
   * 规则：
   * - 只保留 visible=true 且 width > 0 && height > 0 的元素
   * - 计算 bbox 中心点，并限制在图片边界内
   * - 标签格式为 m{internalIndex}
   */
  private buildMarks(
    elements: InteractiveElement[],
    imgWidth: number,
    imgHeight: number,
  ): MarkSpec[] {
    const marks: MarkSpec[] = [];

    for (const el of elements) {
      if (!el.visible) continue;

      const [x, y, w, h] = el.bbox;
      if (w <= 0 || h <= 0) continue;

      const cx = Math.round(x + w / 2);
      const cy = Math.round(y + h / 2);

      // 中心点必须落在图片可视区域内
      if (cx < 0 || cy < 0 || cx > imgWidth || cy > imgHeight) continue;

      // 限制在边界内（给标记留边距）
      const margin = MARK_STYLE.circleRadius + MARK_STYLE.circleStrokeWidth + 2;
      const clampedX = Math.max(margin, Math.min(imgWidth - margin, cx));
      const clampedY = Math.max(margin, Math.min(imgHeight - margin, cy));

      const colorIndex = (el.internalIndex - 1) % MARK_COLORS.length;
      const color = MARK_COLORS[colorIndex];

      marks.push({
        x: clampedX,
        y: clampedY,
        label: `m${el.internalIndex}`,
        color: color.fill,
      });
    }

    return marks;
  }

  /**
   * 构建 SVG 覆盖层
   *
   * 每个标记包含：
   * - 半透明圆点（带白色描边）
   * - 文字描边（作为背景衬底）
   * - 白色文字
   *
   * 使用 viewBox 确保坐标与图片像素 1:1 对应。
   */
  private buildSvgOverlay(width: number, height: number, marks: MarkSpec[]): string {
    const ns = 'http://www.w3.org/2000/svg';
    const { circleRadius, circleStrokeWidth, fontSize, textOffsetX, textOffsetY, textStrokeWidth } =
      MARK_STYLE;

    // 生成所有标记的 SVG 元素
    const markGroups = marks
      .map((mark) => {
        const tx = mark.x + textOffsetX;
        const ty = mark.y + textOffsetY;

        return `
      <g>
        <circle cx="${mark.x}" cy="${mark.y}" r="${circleRadius}"
                fill="${mark.color}" stroke="#ffffff" stroke-width="${circleStrokeWidth}"
                opacity="0.95" />
        <text x="${tx}" y="${ty}"
              font-family="Arial, Helvetica, sans-serif"
              font-size="${fontSize}px"
              font-weight="bold"
              fill="none"
              stroke="#1f2937"
              stroke-width="${textStrokeWidth}"
              paint-order="stroke"
              stroke-linejoin="round">${mark.label}</text>
        <text x="${tx}" y="${ty}"
              font-family="Arial, Helvetica, sans-serif"
              font-size="${fontSize}px"
              font-weight="bold"
              fill="#ffffff">${mark.label}</text>
      </g>`;
      })
      .join('\n');

    return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="${ns}" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
  <defs>
    <style>
      text { user-select: none; }
    </style>
  </defs>
${markGroups}
</svg>`;
  }

  /**
   * 生成 screenshot_ref（与 ScreenshotStore 保持一致）
   */
  private generateRef(filePath: string): string {
    return createHash('sha256').update(filePath).digest('hex').slice(0, 16);
  }
}

/**
 * 全局 SoMMarker 单例实例
 */
export const somMarker = new SoMMarker();
