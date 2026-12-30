// The words of the dashboard about the water of a river: they come with the portal's dashboards, not with every visit.
import i18n from '../../../i18n';
import en from '../../../i18n/locales/orgboards/river-water/en.json';
import sl from '../../../i18n/locales/orgboards/river-water/sl.json';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', words, true, false);
