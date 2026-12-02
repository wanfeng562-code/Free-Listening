export interface LyricLine { time: number; text: string }
export function parseLrc(content: string): LyricLine[] {
  const lines: LyricLine[] = [];
  const offset = Number(content.match(/\[offset:([+-]?\d+)\]/i)?.[1] || 0);
  for (const line of content.split(/\r?\n/)) {
    const times = [...line.matchAll(/\[(\d+):(\d+(?:\.\d+)?)\]/g)];
    const text = line.replace(/\[[^\]]*\]/g, '').trim();
    for (const match of times) lines.push({ time: Number(match[1]) * 60000 + Number(match[2]) * 1000 + offset, text });
  }
  return lines.sort((a, b) => a.time - b.time);
}
export function lyricIndex(lines: LyricLine[], position: number, offset = 0) {
  let lo = 0, hi = lines.length - 1, result = -1;
  while (lo <= hi) { const mid = (lo + hi) >> 1; if (lines[mid].time <= position - offset) { result = mid; lo = mid + 1; } else hi = mid - 1; }
  return result;
}
export const formatTime = (ms: number) => { const total = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`; };
