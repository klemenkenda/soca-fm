// The words of the assistant come with its own chunk, not with the first load of the site.
import i18n from '../../i18n';
import en from '../../i18n/locales/assist/en.json';
import sl from '../../i18n/locales/assist/sl.json';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { assist: words }, true, false);
