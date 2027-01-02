// The words of the running bands: they come with them, not with every visit.
import i18n from '../../../i18n';
import en from '../../../i18n/locales/bands/en.json';
import sl from '../../../i18n/locales/bands/sl.json';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', words, true, false);
