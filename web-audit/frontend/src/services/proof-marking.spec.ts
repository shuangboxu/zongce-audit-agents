import { describe, expect, it } from 'vitest'
import { DEFAULT_MARKER_COLOR, expandDetectedBox, markerLineWidth, pointInContainedImage } from './proof-marking'

describe('proof marking presentation', () => {
  it('adds visible padding around an automatically detected box', () => {
    const result = expandDetectedBox([0.25, 0.3, 0.2, 0.1], 1000, 800)
    expect(result[0]).toBeCloseTo(0.24)
    expect(result[1]).toBeCloseTo(0.2875)
    expect(result[2]).toBeCloseTo(0.22)
    expect(result[3]).toBeCloseTo(0.125)
  })

  it('keeps expanded boxes inside the image', () => {
    const result = expandDetectedBox([0.002, 0.004, 0.996, 0.994], 500, 500)
    expect(result[0]).toBe(0)
    expect(result[1]).toBe(0)
    expect(result[0] + result[2]).toBe(1)
    expect(result[1] + result[3]).toBe(1)
  })

  it('uses a strong but bounded line width', () => {
    expect(markerLineWidth(300, 200)).toBe(7)
    expect(markerLineWidth(6000, 4000)).toBe(18)
  })

  it('defaults to a high-contrast blue', () => {
    expect(DEFAULT_MARKER_COLOR).toBe('#0067E8')
  })

  it('maps pointer coordinates through horizontal contain letterboxing', () => {
    const point = pointInContainedImage(400, 300, { left: 100, top: 100, width: 600, height: 400 }, 200, 400)
    expect(point[0]).toBeCloseTo(0.5)
    expect(point[1]).toBeCloseTo(0.5)
  })

  it('maps pointer coordinates through vertical contain letterboxing and clamps outside points', () => {
    expect(pointInContainedImage(300, 300, { left: 100, top: 100, width: 400, height: 400 }, 400, 200)).toEqual([0.5, 0.5])
    expect(pointInContainedImage(50, 700, { left: 100, top: 100, width: 400, height: 400 }, 400, 200)).toEqual([0, 1])
  })
})
