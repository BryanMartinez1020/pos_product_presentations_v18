/** @odoo-module **/

import { localization } from "@web/core/l10n/localization";
import { registry } from "@web/core/registry";
import { MonetaryField, monetaryField } from "@web/views/fields/monetary/monetary_field";

class PresentationPriceField extends MonetaryField {
    get inputOptions() {
        const options = super.inputOptions;
        return {
            ...options,
            parse(value) {
                const decimal = value.trim().match(/^([+-]?\d*)([.,])(\d+)$/);
                if (decimal) {
                    const [, integer, separator, fraction] = decimal;
                    // Keep localized grouping for values such as 1.234, while
                    // treating cents entered as 0.18 or 0,18 as decimals.
                    const grouped = separator === localization.thousandsSep &&
                        /^[+-]?[1-9]\d{0,2}$/.test(integer) && fraction.length === 3;
                    if (!grouped) {
                        return Number(integer + "." + fraction);
                    }
                }
                return options.parse(value);
            },
        };
    }
}

registry.category("fields").add("presentation_price", {
    ...monetaryField,
    component: PresentationPriceField,
});
