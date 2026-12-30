// The words of the municipality's pages of sensors and maps: they come with those pages, not with every visit.
import i18n from '../i18n';
import en from '../i18n/locales/orgpages/en.json';
import sl from '../i18n/locales/orgpages/sl.json';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', words, true, false);
