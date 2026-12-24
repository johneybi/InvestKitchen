// Adapted from QUILT Overview Lab / hts-treemap.ts. See reviews/day-flow.md.
import type { Sector } from './market';

interface Rect {
    x: number;
    y: number;
    width: number;
    height: number;
}
const whole: Rect = { x: 0, y: 0, width: 100, height: 100 };
type Node<T> = { value: T; base: number; weight: number };
function sum<T>(nodes: Node<T>[], key: 'base' | 'weight') {
    return nodes.reduce((total, node) => total + node[key], 0);
}

// 분할 방향과 묶음은 기준가로 고정한다. 시세가 바뀔 때는 경계만 이동한다.
function split<T>(
    nodes: Node<T>[],
    base: Rect = whole,
    live: Rect = whole
): Array<{ value: T; rect: Rect; base: Rect }> {
    if (!nodes.length) return [];
    if (nodes.length === 1) return [{ value: nodes[0].value, rect: live, base }];
    const half = sum(nodes, 'base') / 2;
    let count = 1;
    let running = nodes[0].base;
    while (
        count < nodes.length - 1 &&
        Math.abs(running + nodes[count].base - half) < Math.abs(running - half)
    ) {
        running += nodes[count++].base;
    }
    const left = nodes.slice(0, count);
    const right = nodes.slice(count);
    // In the three-name fixture, give the narrower pair two rows if both labels fit.
    const stackPair = nodes.length === 2 && base.width < 158 && base.height >= 71;
    const vertical = !stackPair && base.width >= base.height;
    function divide(rect: Rect, share: number): [Rect, Rect] {
        const { width, height, x, y } = rect;
        const cut = (vertical ? width : height) * share;
        return vertical
            ? [
                  { ...rect, width: cut },
                  { ...rect, x: x + cut, width: width - cut }
              ]
            : [
                  { ...rect, height: cut },
                  { ...rect, y: y + cut, height: height - cut }
              ];
    }
    const [a, b] = divide(base, running / (half * 2));
    const [c, d] = divide(live, sum(left, 'weight') / sum(nodes, 'weight'));
    return [...split(left, a, c), ...split(right, b, d)];
}

// 같은 줄의 업종은 제목과 바닥선을 맞춘다. 큰 업종부터 배치해 뒤쪽 줄에 더 많은 업종을 넣는다.
function sectorRows<T extends { weight: number; base: number }>(
    groups: T[],
    width: number,
    height: number,
    header: number
) {
    const gap = width < 540 ? 5 : 8;
    const counts = groups.length === 9
        ? (width >= 790 ? [3, 3, 3] : width >= 535 ? [2, 2, 2, 3] : [1, 2, 2, 2, 2])
        : width >= 850
            ? [3, 4, 5]
            : width >= 580
              ? [2, 3, 3, 4]
              : width >= 435
                ? [2, 2, 2, 3, 3]
                : [2, 2, 2, 2, 2, 2];
    const rows = [];
    let start = 0;
    while (start < groups.length) {
        const columns = counts[rows.length] ?? counts[counts.length - 1];
        const row = groups.slice(start, start + columns);
        const usable = width - gap * (row.length - 1);
        const weight = row.reduce((total, g) => total + g.weight, 0);
        const base = row.reduce((total, g) => total + g.base, 0);
        rows.push({ row, usable, weight, base });
        start += row.length;
    }
    // 각 줄의 유효 폭이 다르므로, 제목과 간격을 뺀 순면적이 시총에 비례하도록 높이를 역산한다.
    const available = height - rows.length * header - (rows.length - 1) * gap;
    const scale = available / rows.reduce((total, r) => total + r.weight / r.usable, 0);
    const baseScale = available / rows.reduce((total, r) => total + r.base / r.usable, 0);
    let y = 0;
    return rows.flatMap(({ row, usable, weight, base }) => {
        const h = (scale * weight) / usable;
        let x = 0;
        const boxes = row.map((group) => {
            const w = (usable * group.weight) / weight;
            const rect = { x, y, width: w, height: h + header };
            x += w + gap;
            const reference = {
                x: 0,
                y: 0,
                width: (usable * group.base) / base,
                height: (baseScale * base) / usable
            };
            return { group, rect, reference };
        });
        y += h + header + gap;
        return boxes;
    });
}

export function treemap(inputs: Sector[], industry: string, width: number, height: number) {
    const groups = inputs.map((sector) => {
        const members = sector.stocks.map((member) => ({
            value: member,
            base: member.previousCap,
            weight: member.marketCap
        })).sort((a, b) => b.base - a.base);
        return {
            name: sector.name,
            value: members,
            base: sum(members, 'base'),
            weight: sum(members, 'weight'),
            rate: sector.change
        };
    }).filter((group) => group.value.length).sort((a,b) => b.base - a.base);
    const market = sum(groups, 'weight');
    const header = width < 540 ? 24 : 28;
    const sectors = sectorRows(groups, width, height, header).map(({ group, rect, reference }) => {
        const hidden = !!industry && industry !== group.name;
        const frame = industry === group.name ? { x: 0, y: 0, width, height } : rect;
        const h = frame.height - header;
        const bounds =
            industry === group.name ? { x: 0, y: 0, width: frame.width, height: h } : reference;
        const tiles = split(group.value, bounds).map(({ value: row, rect: local }) => ({
            row,
            local,
            // 키보드 이동과 툴팁 위치는 지도 전체를 기준으로 계산한다.
            box: {
                x: (100 * frame.x) / width + (local.x * frame.width) / width,
                y: (100 * (frame.y + header)) / height + (local.y * h) / height,
                width: (local.width * frame.width) / width,
                height: (local.height * h) / height
            },
            share: (100 * row.marketCap) / market,
            sectorShare: (100 * row.marketCap) / group.weight
        }));
        return { name: group.name, rate: group.rate, hidden, frame, tiles };
    });
    return { sectors, groups, header };
}
