/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { accountTaxHelpers } from "@account/helpers/account_tax";
import { BarcodeReader } from "@point_of_sale/app/barcode/barcode_reader_service";
import { useBarcodeReader } from "@point_of_sale/app/barcode/barcode_reader_hook";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { PresentationDialog } from "../components/presentation_dialog";

patch(BarcodeReader.prototype, {
    async _scan(code) {
        // Presentation codes are literal values, even with a GS1 nomenclature.
        if (code && !this.exclusiveCbMap) {
            for (const callbacks of this.cbMaps) {
                if (callbacks.presentation && await callbacks.presentation(code)) {
                    return;
                }
            }
        }
        return super._scan(code);
    },
});

patch(ProductScreen.prototype, {
    setup() {
        super.setup(...arguments);
        useBarcodeReader({ presentation: this._barcodePresentationAction });
    },

    async _barcodePresentationAction(barcode) {
        const presentation = this.pos.models["pos.product.presentation"]?.find(
            (record) => record.barcode === barcode
        );
        if (!presentation) {
            return false;
        }

        let product = presentation.product_id;
        if (!product) {
            const records = await this.pos.data.callRelated(
                "pos.session", "load_presentation_barcode_product", [[this.pos.session.id], barcode], {}, false
            );
            product = records?.["product.product"]?.[0];
            if (!product) {
                this.barcodeReader.showNotFoundNotification({ code: barcode });
                return true;
            }
            await this.pos.processProductAttributesByProducts([product]);
            await this.pos._loadMissingPricelistItems([product]);
        }
        if (product.isCombo() || product.to_weight || product.isTracked()) {
            this.notification.add(
                _t("El escaneo de presentaciones requiere un producto sin combo, báscula ni seguimiento por lote o serie."),
                { type: "warning" }
            );
            return true;
        }

        const totalUnits = presentation.quantity_units;
        const { priceUnit } = this._getPresentationPriceDetails(product, presentation, totalUnits);
        const line = await this.pos.addLineToCurrentOrder({
            product_id: product,
            qty: totalUnits,
            price_unit: priceUnit,
        }, { code: { type: "product", code: barcode } }, false);
        this._applyPresentation(line, {
            presentation, totalUnits, packageCount: 1, extraUnits: 0, priceUnit,
        });
        this.numberBuffer.reset();
        return true;
    },

    async _selectPresentation(product, presentations) {
        return await makeAwaitable(this.dialog, PresentationDialog, {
            product,
            presentations,
            currency: this.pos.currency,
            quantityStep: Math.max(
                product.uom_id?.rounding || 1,
                10 ** -this.pos.models["decimal.precision"].find(
                    (precision) => precision.name === "Product Unit of Measure"
                ).digits
            ),
            canEditTotal: this.pos.cashierHasPriceControlRights(),
            getPriceDetails: (presentation, quantity, targetTotal) =>
                this._getPresentationPriceDetails(product, presentation, quantity, targetTotal),
        });
    },

    _getPresentationPriceDetails(product, presentation, quantity, targetTotal) {
        const catalogUnitPrice = (presentation.discounted_price ?? presentation.price) /
            presentation.quantity_units;
        const values = this.pos.prepareProductBaseLineForTaxesComputationExtraValues(product, catalogUnitPrice);
        const taxOptions = {
            rounding_method: "round_globally",
            product: values.product_id,
            product_uom: product.uom_id,
        };
        const taxDetails = accountTaxHelpers.get_tax_details(
            values.tax_ids,
            targetTotal === undefined ? catalogUnitPrice : targetTotal / quantity,
            targetTotal === undefined ? 1 : quantity,
            { ...taxOptions, special_mode: targetTotal === undefined ? "total_excluded" : "total_included" }
        );
        const includedTaxes = taxDetails.taxes_data.reduce(
            (sum, detail) => sum + (detail.tax.price_include ? detail.tax_amount : 0),
            0
        );
        const priceUnit = targetTotal === undefined
            ? catalogUnitPrice + includedTaxes
            : (taxDetails.total_excluded + includedTaxes) / quantity;
        const totalAtPrice = (price) => {
            const baseLine = accountTaxHelpers.prepare_base_line_for_taxes_computation({}, {
                ...values,
                product_uom_id: product.uom_id,
                price_unit: price,
                quantity,
            });
            accountTaxHelpers.add_tax_details_in_base_line(baseLine, this.pos.company);
            accountTaxHelpers.round_base_lines_tax_details([baseLine], this.pos.company);
            return baseLine.tax_details.total_included_currency;
        };
        const total = totalAtPrice(priceUnit);
        if (targetTotal === undefined || Math.abs(total - targetTotal) <= 1e-8 || priceUnit < 0) {
            return { priceUnit, total };
        }

        // Rounding the base and taxes separately can move the total by a cent.
        // Find a nearby unit price that reaches the requested currency amount.
        const rounding = values.currency_id.rounding;
        let lowerPrice = Math.max(0, priceUnit - rounding / quantity);
        let upperPrice = priceUnit + rounding / quantity;
        for (let attempt = 0; attempt < 32; attempt++) {
            const candidate = (lowerPrice + upperPrice) / 2;
            const candidateTotal = totalAtPrice(candidate);
            if (Math.abs(candidateTotal - targetTotal) <= 1e-8) {
                return { priceUnit: candidate, total: candidateTotal };
            }
            if (candidateTotal < targetTotal) {
                lowerPrice = candidate;
            } else {
                upperPrice = candidate;
            }
        }
        return { priceUnit, total };
    },

    _getPresentations(product) {
        return this.pos.models["pos.product.presentation"]
            ?.filter((p) => p.product_id?.id === product.id && p.quantity_units > 0) || [];
    },

    _applyPresentation(line, { presentation, totalUnits, packageCount, extraUnits, priceUnit }) {
        if (!line) {
            return;
        }
        const units = totalUnits;
        const quantityResult = line.set_quantity(units, true);
        // Another POS extension (for example, the stock restriction module)
        // may reject set_quantity without throwing. Never leave the initial
        // one-unit line priced with the presentation's divided unit price.
        if (Math.abs(line.qty - units) > 1e-8) {
            const order = line.order_id;
            line.delete();
            order.recomputeOrderData();
            this.notification.add(
                quantityResult?.body ||
                    `No fue posible asignar ${units} unidades. Revise las existencias del producto.`,
                {
                    title: quantityResult?.title || "No se agregó la presentación",
                    type: "warning",
                }
            );
            return false;
        }
        line.update({
            price_type: "manual",
            price_unit: priceUnit,
            presentation_id: presentation,
            presentation_name: presentation.name,
            presentation_qty: packageCount,
            presentation_extra_qty: extraUnits,
            presentation_factor: presentation.quantity_units,
            presentation_price: priceUnit * presentation.quantity_units,
        });
        line.order_id.recomputeOrderData();
        return line;
    },

    async addProductToOrder(product) {
        // Resolve the concrete variant through Odoo's native configurator before
        // looking up presentations, since they belong to product.product.
        if (product.isConfigurable?.()) {
            const line = await this.pos.addLineToCurrentOrder({
                product_id: product,
                price_unit: product.get_price(this.currentOrder.pricelist_id, 1),
                price_type: "original",
            }, {});
            if (!line) {
                return;
            }
            const presentations = this._getPresentations(line.product_id);
            if (!presentations.length) {
                line.set_unit_price(line.product_id.get_price(
                    line.order_id.pricelist_id,
                    line.qty,
                    line.price_extra
                ));
                line.price_type = "original";
                line.order_id.recomputeOrderData();
                return line;
            }
            const selected = await this._selectPresentation(line.product_id, presentations);
            if (!selected) {
                const order = line.order_id;
                line.delete();
                order.recomputeOrderData();
                return;
            }
            if (!await this.pos.checkPresentationQuantity(
                line.order_id, line.product_id, selected.totalUnits, line.qty
            )) {
                const order = line.order_id;
                order.removeOrderline(line);
                order.recomputeOrderData();
                return;
            }
            return this._applyPresentation(line, selected);
        }

        // These product flows remain entirely native and outside this MVP.
        if (product.isCombo?.() || product.to_weight || product.isTracked?.()) {
            return super.addProductToOrder(product);
        }
        const presentations = this._getPresentations(product);
        if (!presentations.length) {
            return super.addProductToOrder(product);
        }
        const minimumQuantity = Math.min(...presentations.map((presentation) => presentation.quantity_units));
        if (!await this.pos.checkPresentationQuantity(this.currentOrder, product, minimumQuantity)) {
            return;
        }
        const selected = await this._selectPresentation(product, presentations);
        if (!selected) {
            return;
        }
        const { totalUnits, priceUnit } = selected;
        // Explicit price disables line merging; keeping quantity in units
        // preserves Odoo's native stock movements.
        const line = await this.pos.addLineToCurrentOrder({
            product_id: product,
            qty: totalUnits,
            price_unit: priceUnit,
        }, { merge: false });
        return this._applyPresentation(line, selected);
    },
});
