// «Confronta con…»: measured A/B between two proposals of the same step, also
// across branches (compare). The second side can be watched in the same player.
import { useQuery } from '@tanstack/react-query';
import { useId, useMemo } from 'react';
import { useApi } from '../../api/context';
import { qk } from '../../api/queries';
import type { Comparison, NodeLight } from '../../api/v3';
import { errorMessage } from '../../app/actions';
import { useProject } from '../../app/project';
import { Skeleton, StatusBanner } from '../../design/primitives';
import { formatCountDelta, formatDelta, formatDuration, formatLufs, formatTimecode } from '../../domain/format';
import { orderedByPath, pathLabel } from '../../domain/tree';

export function ComparePanel({ node, value, onChange }: { node: NodeLight; value: string; onChange: (id: string) => void }) {
  const { session, index } = useProject();
  const api = useApi();
  const selectId = useId();
  const candidates = useMemo(() => {
    const same = index.tree.nodes.filter((n) => n.stage === node.stage && n.node_id !== node.node_id);
    const siblings = orderedByPath(index, same.filter((n) => n.parent_id === node.parent_id));
    const others = orderedByPath(index, same.filter((n) => n.parent_id !== node.parent_id));
    return { siblings, others };
  }, [index, node]);
  const comparison = useQuery({
    queryKey: qk.compare(session, node.node_id, value),
    enabled: Boolean(value),
    queryFn: () => api.compare(session, node.node_id, value),
    staleTime: 60_000,
  });
  const other = value ? index.byId.get(value) : undefined;

  if (candidates.siblings.length + candidates.others.length === 0) return null;

  return (
    <section className="ps-detail__section ps-compare" aria-labelledby={`${selectId}-h`}>
      <h3 id={`${selectId}-h`} className="ps-detail__heading">
        Confronta con…
      </h3>
      <select id={selectId} aria-labelledby={`${selectId}-h`} className="ps-field__input" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Scegli una proposta</option>
        {candidates.siblings.length > 0 && (
          <optgroup label="Stesso percorso">
            {candidates.siblings.map((n) => (
              <option key={n.node_id} value={n.node_id}>
                {n.title}
                {n.status === 'discarded' ? ' (scartata)' : n.status === 'kept' ? ' (portata avanti)' : ''}
              </option>
            ))}
          </optgroup>
        )}
        {candidates.others.length > 0 && (
          <optgroup label="Altri percorsi">
            {candidates.others.map((n) => (
              <option key={n.node_id} value={n.node_id}>
                {pathLabel(index, n)}
              </option>
            ))}
          </optgroup>
        )}
      </select>
      {value && comparison.isLoading && <Skeleton lines={3} />}
      {value && comparison.isError && (
        <StatusBanner tone="danger" title="Confronto non riuscito">
          {errorMessage(comparison.error)}
        </StatusBanner>
      )}
      {comparison.data && other && <CompareTable comparison={comparison.data} a={node} b={other} />}
    </section>
  );
}

function CompareTable({ comparison, a, b }: { comparison: Comparison; a: NodeLight; b: NodeLight }) {
  const [sa, sb] = comparison.sides;
  if (!sa || !sb) return null;
  const rows: { label: string; a: string; b: string; delta: string }[] = [
    { label: 'Durata', a: formatDuration(sa.duration_ms), b: formatDuration(sb.duration_ms), delta: formatDelta(comparison.deltas.duration_ms) },
    { label: 'Raccordi', a: String(sa.joins), b: String(sb.joins), delta: formatCountDelta(comparison.deltas.joins) },
    { label: 'Raccordi a rischio', a: String(sa.risky_joins), b: String(sb.risky_joins), delta: formatCountDelta(sb.risky_joins - sa.risky_joins) },
    { label: 'Sottotitoli', a: String(sa.captions), b: String(sb.captions), delta: formatCountDelta(sb.captions - sa.captions) },
    { label: 'Problemi', a: String(sa.issues), b: String(sb.issues), delta: formatCountDelta(comparison.deltas.issues) },
    { label: 'Volume', a: formatLufs(sa.loudness_lufs), b: formatLufs(sb.loudness_lufs), delta: '' },
  ];
  const ranges = comparison.deltas.changed_ranges;
  return (
    <div className="ps-compare__result">
      <table className="ps-compare__table ps-num">
        <caption className="ps-visually-hidden">
          Confronto tra {a.title} e {b.title}
        </caption>
        <thead>
          <tr>
            <th scope="col">
              <span className="ps-visually-hidden">Misura</span>
            </th>
            <th scope="col">Questa</th>
            <th scope="col" className="ps-compare__b">
              {b.title}
            </th>
            <th scope="col">Differenza</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label}>
              <th scope="row">{row.label}</th>
              <td>{row.a}</td>
              <td>{row.b}</td>
              <td className="ps-compare__delta">{row.delta}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="ps-detail__note ps-num">
        {ranges.length === 0
          ? 'Nessun tratto diverso tra le due proposte.'
          : `${ranges.length} ${ranges.length === 1 ? 'tratto diverso' : 'tratti diversi'}: ${ranges
              .slice(0, 4)
              .map((r) => `${formatTimecode(r.output_start_ms)}–${formatTimecode(r.output_end_ms)}`)
              .join(', ')}`}
        {comparison.matched_instants.length > 0 ? ` · ${comparison.matched_instants.length} momenti allineati per l'ascolto` : ''}
      </p>
      {b.preview.status === 'ready' ? (
        <p className="ps-detail__note">Guarda «{b.title}» con il selettore sopra il player.</p>
      ) : (
        <p className="ps-detail__note">Per guardarla serve la sua anteprima: creala dal selettore del player.</p>
      )}
    </div>
  );
}
