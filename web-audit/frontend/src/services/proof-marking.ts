export type ProofBox = [number, number, number, number]

export const DEFAULT_MARKER_COLOR = '#0067E8'

export function expandDetectedBox(
  box: ProofBox,
  imageWidth: number,
  imageHeight: number,
): ProofBox {
  if (imageWidth <= 0 || imageHeight <= 0) return [...box]

  const padding = Math.max(10, Math.min(24, Math.min(imageWidth, imageHeight) / 80))
  const left = Math.max(0, box[0] - padding / imageWidth)
  const top = Math.max(0, box[1] - padding / imageHeight)
  const right = Math.min(1, box[0] + box[2] + padding / imageWidth)
  const bottom = Math.min(1, box[1] + box[3] + padding / imageHeight)
  return [left, top, right - left, bottom - top]
}

export function markerLineWidth(imageWidth: number, imageHeight: number): number {
  return Math.max(7, Math.min(18, Math.round(Math.min(imageWidth, imageHeight) / 90)))
}

export interface MarkerViewport {
  left: number
  top: number
  width: number
  height: number
}

export function pointInContainedImage(
  clientX: number,
  clientY: number,
  viewport: MarkerViewport,
  imageWidth: number,
  imageHeight: number,
): [number, number] {
  if (viewport.width <= 0 || viewport.height <= 0 || imageWidth <= 0 || imageHeight <= 0) return [0, 0]
  const scale = Math.min(viewport.width / imageWidth, viewport.height / imageHeight)
  const renderedWidth = imageWidth * scale
  const renderedHeight = imageHeight * scale
  const renderedLeft = viewport.left + (viewport.width - renderedWidth) / 2
  const renderedTop = viewport.top + (viewport.height - renderedHeight) / 2
  return [
    Math.max(0, Math.min(1, (clientX - renderedLeft) / renderedWidth)),
    Math.max(0, Math.min(1, (clientY - renderedTop) / renderedHeight)),
  ]
}
