// The words of the search for events: they come with its pages, not with every visit.
import i18n from '../../i18n';
import en from '../../i18n/locales/orgevents/en.json';
import sl from '../../i18n/locales/orgevents/sl.json';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', words, true, false);
