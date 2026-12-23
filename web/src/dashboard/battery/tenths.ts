import { locale } from '../../format';

/** Always one decimal: in Slovenian it is "7,0 leta", but "7 let". */
export const tenths = (v: number, lang: string) => v.toLocaleString(locale(lang), { minimumFractionDigits: 1, maximumFractionDigits: 1 });
