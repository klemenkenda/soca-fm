// The data proposed for training a forecasting model (D-207): a chunk of its own, and its words with it.
import { useTranslation } from 'react-i18next';

import { ApiError } from '../../api/client';
import { Answer } from '../../components/states';
import i18n from '../../i18n';
import en from '../../i18n/locales/training/en.json';
import sl from '../../i18n/locales/training/sl.json';
import type { Of } from '../spec';
import { Context } from './Context';
import { usePlan } from './data';
import { Proposal } from './Proposal';
import { Single } from './Single';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { training: words }, true, false);

const VIEWS = { proposal: Proposal, single: Single, context: Context };

export default function Training({ view }: { view: NonNullable<Of<'training_data'>['view']> }) {
  const View = VIEWS[view];
  const { t } = useTranslation();
  const query = usePlan();
  if (query.error instanceof ApiError && query.error.status === 404) return <p>{t('training.notYet')}</p>;
  return <Answer query={query}>{(plan) => <View plan={plan} />}</Answer>;
}
