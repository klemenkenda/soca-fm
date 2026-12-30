// Whose power cuts are not here: none shown says nothing of the places that such a company supplies.
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../api/client';
import { placeName } from '../placeName';
import { useOrg } from './context';

export type Distributor = Schemas['OrgDistributor'];

/** Of the companies in these municipalities, those without cuts here. `whole`: no cut of any of these places can be known. */
export function gapOf(distributors: Distributor[] | null | undefined, ids: number[]): { missing: Distributor[]; whole: boolean } {
  const here = (distributors ?? []).filter((d) => d.municipalities.some((id) => ids.includes(id)));
  const missing = here.filter((d) => !d.covered);
  return { missing, whole: here.length > 0 && missing.length === here.length };
}

/** For wherever cuts are spoken of. `text` is null where nothing is missing, and for who may not see cuts at all. */
export function useCutsGap(ids: number[]): { text: string | null; whole: boolean } {
  const { t, i18n } = useTranslation();
  const { distributors, municipality, neighbours } = useOrg();
  const { missing, whole } = gapOf(distributors, ids);
  if (missing.length === 0) return { text: null, whole };
  const names = new Intl.ListFormat(i18n.language, { type: 'conjunction' });
  const said = missing.map((d) => {
    // every company is called "Elektro" and a place, and in Slovenian the first word is declined
    const company = d.company.replace(/^Elektro /, '');
    const at = d.municipalities.filter((id) => ids.includes(id));
    if (ids.length === 1) return t(d.part.includes(ids[0]!) ? 'org.cutsGap.part' : 'org.cutsGap.all', { company });
    const places = [municipality, ...neighbours].filter((m) => at.includes(m.entity_id)).map((m) => placeName(m.name, t) + (d.part.includes(m.entity_id) ? ` (${t('org.cutsGap.inPart')})` : ''));
    return t('org.cutsGap.places', { company, places: names.format(places) });
  });
  return { text: said.join(' '), whole };
}
