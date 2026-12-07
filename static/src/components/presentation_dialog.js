/** @odoo-module **/
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { roundPrecision } from "@web/core/utils/numbers";
import { _t } from "@web/core/l10n/translation";
import { formatCurrency } from "@point_of_sale/app/models/utils/currency";

export class PresentationDialog extends Component {
    static template = "pos_product_presentations_v18.PresentationDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        product: Object,
        presentations: Array,
        currency: Object,
        quantityStep: Number,
        getPriceDetails: Function,
        canEditTotal: Boolean,
        getPayload: Function,
    };

    setup() {
        const first = this.sortedPresentations[0];
        this.state = useState({ presentationId: String(first.id), extraUnits: "0", customTotal: "", error: "" });
    }

    get sortedPresentations() {
        return [...this.props.presentations].sort(
            (a, b) => a.quantity_units - b.quantity_units || a.sequence - b.sequence || a.id - b.id
        );
    }

    get selected() {
        return this.sortedPresentations.find((p) => String(p.id) === this.state.presentationId);
    }

    get nextPresentation() {
        return this.sortedPresentations.find((p) => p.quantity_units > this.selected.quantity_units);
    }

    get maxExtraUnits() {
        return this.nextPresentation
            ? Math.max(0, this.roundQuantity(this.nextPresentation.quantity_units - this.selected.quantity_units - this.props.quantityStep))
            : null;
    }

    get extraUnits() {
        return Number(String(this.state.extraUnits).replace(",", "."));
    }

    get totalUnits() {
        return this.roundQuantity(this.selected.quantity_units + (Number.isFinite(this.extraUnits) ? this.extraUnits : 0));
    }

    get packageCount() {
        return Math.floor(this.totalUnits / this.selected.quantity_units + 1e-9);
    }

    get remainderUnits() {
        return this.roundQuantity(this.totalUnits - this.packageCount * this.selected.quantity_units);
    }

    get subtotal() {
        return this.props.getPriceDetails(this.selected, this.totalUnits).total;
    }

    selectPresentation(presentation) {
        this.state.presentationId = String(presentation.id);
        this.state.extraUnits = "0";
        this.state.customTotal = "";
        this.state.error = "";
    }

    roundQuantity(value) {
        return Number(roundPrecision(value, this.props.quantityStep).toPrecision(15));
    }

    changeExtraUnits(delta) {
        const current = Number.isFinite(this.extraUnits) ? this.extraUnits : 0;
        const increment = Math.max(
            this.props.quantityStep,
            this.roundQuantity(Math.min(1, this.selected.quantity_units))
        );
        let value = Math.max(0, this.roundQuantity(current + delta * increment));
        if (this.maxExtraUnits !== null) {
            value = Math.min(value, this.maxExtraUnits);
        }
        this.state.extraUnits = String(value);
        this.state.error = "";
    }

    formatPrice(value, hasSymbol = true) {
        return formatCurrency(value, this.props.currency, hasSymbol);
    }

    presentationUnitPrice(presentation) {
        return this.props.getPriceDetails(presentation, 1).total;
    }

    presentationTotal(presentation) {
        return this.props.getPriceDetails(presentation, presentation.quantity_units).total;
    }

    confirm() {
        const extraUnits = this.extraUnits;
        if (!Number.isFinite(extraUnits) || extraUnits < 0 ||
            Math.abs(extraUnits - this.roundQuantity(extraUnits)) > this.props.quantityStep * 1e-8) {
            this.state.error = _t("Ingrese una cantidad válida en incrementos de %s.", this.props.quantityStep);
            return;
        }
        if (this.maxExtraUnits !== null && extraUnits > this.maxExtraUnits) {
            this.state.error = _t(
                "Esta presentación permite como máximo %s unidades adicionales. Para %s unidades seleccione %s.",
                this.maxExtraUnits,
                this.nextPresentation.quantity_units,
                this.nextPresentation.name
            );
            return;
        }
        if (!Number.isFinite(this.totalUnits) || this.totalUnits <= 0) {
            this.state.error = _t("La cantidad total no es válida.");
            return;
        }
        const enteredTotal = this.state.customTotal.trim();
        let targetTotal;
        if (this.props.canEditTotal && enteredTotal) {
            targetTotal = Number(enteredTotal.replace(",", "."));
            if (!/^\d+(?:[.,]\d+)?$/.test(enteredTotal) || !Number.isFinite(targetTotal)) {
                this.state.error = _t("Ingrese un total con impuestos válido, mayor o igual a cero.");
                return;
            }
        }
        const { priceUnit, total } = this.props.getPriceDetails(this.selected, this.totalUnits, targetTotal);
        if (targetTotal !== undefined &&
            (!Number.isFinite(priceUnit) || priceUnit < 0 || Math.abs(total - targetTotal) > 1e-8)) {
            this.state.error = _t("El total ingresado no se puede aplicar con los impuestos y el redondeo de esta venta.");
            return;
        }
        this.props.getPayload({
            priceUnit,
            presentation: this.selected,
            totalUnits: this.totalUnits,
            packageCount: this.packageCount,
            extraUnits: this.remainderUnits,
        });
        this.props.close();
    }

    cancel() {
        this.props.getPayload(null);
        this.props.close();
    }
}
