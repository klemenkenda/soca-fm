// The words of the dashboard of traffic and bicycles: they come with it, not with every visit.
import i18n from '../../../i18n';
import en from '../../../i18n/locales/orgboards/traffic/en.json';
import sl from '../../../i18n/locales/orgboards/traffic/sl.json';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', words, true, false);
