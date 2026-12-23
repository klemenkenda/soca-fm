// What is said of the time blocks, each with what the data say (D-191). The numbers are those of the study.
import { useWords } from '../radiation/words';
import css from './charge.module.css';

const CLAIMS = [
  ['winter', 'yes'], ['summer', 'no'], ['newHours', 'partly'], ['price', 'partly'],
  ['moved', 'partly'], ['who', 'yes'], ['money', 'no'], ['sum', 'open'],
] as const; // prettier-ignore
const SIGN = { yes: '✓', no: '✕', partly: '≈', open: '?' };
const SOURCES = [
  ['report2025', 'https://www.agen-rs.si/web/portal/-/porocilo-o-stanju-na-podrocju-energetike-v-sloveniji-v-letu-2025'],
  ['report2024', 'https://www.agen-rs.si/web/portal/-/porocilo-o-stanju-na-podrocju-energetike-v-sloveniji-v-letu-2024'],
  ['act', 'https://www.agen-rs.si/documents/10926/554036/Sprejeti-akt_20251006/893bdb24-a92b-4596-a044-df93eb81b186'],
  ['tariffs2027', 'https://www.agen-rs.si/web/portal/-/prihodki-iz-omreznine-tudi-v-2027-ostajajo-enaki'],
  ['lists', 'https://www.sodo.si/ceniki/2027-01-01/cenik-omreznin'],
  ['sta', 'https://www.tax-fin-lex.si/Home/Novica/36531'],
] as const;

export function Claims() {
  const { t } = useWords();
  return (
    <>
      <ul className={css.claims}>
        {CLAIMS.map(([key, says]) => (
          <li key={key}>
            <span className={css.says} data-says={says}><b aria-hidden="true">{SIGN[says]}</b> {t(`networkCharge.says.${says}`)}</span>
            <h3>{t(`networkCharge.claim.${key}.title`)}</h3>
            <p>{t(`networkCharge.claim.${key}.text`)}</p>
            <p className={css.note}>{t(`networkCharge.claim.${key}.limit`)}</p>
          </li>
        ))}
      </ul>
      <p className={css.note}>{t('networkCharge.lines')}</p>
      <p className={css.note}>
        {t('networkCharge.sources')}{' '}
        {SOURCES.map(([key, url], i) => (
          <span key={key}>{i > 0 && ', '}<a href={url} target="_blank" rel="noreferrer">{t(`networkCharge.source.${key}`)}</a></span>
        ))}
        {'. '}{t('networkCharge.studied')}
      </p>
    </>
  ); // prettier-ignore
}
