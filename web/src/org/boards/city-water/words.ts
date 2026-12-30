// The words of the dashboard of the water under a city: they come with it, not with every visit.
import i18n from '../../../i18n';
import en from '../../../i18n/locales/orgboards/city-water/en.json';
import sl from '../../../i18n/locales/orgboards/city-water/sl.json';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', words, true, false);
