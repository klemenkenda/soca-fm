import { locale } from '../../format';

/** An amount in USD without its sign: cents, and more digits for the price of one call, which is often under a cent. */
export function money(value: number, lang: string): string {
  const small = value > 0 && value < 0.01;
  return new Intl.NumberFormat(locale(lang), small ? { maximumSignificantDigits: 2 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
}
