/** @odoo-module **/
import { Component, xml } from "@odoo/owl";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { Mutex } from "@web/core/utils/concurrency";
import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PosStore } from "@point_of_sale/app/store/pos_store";

class InsufficientStockDialog extends Component {
    static components = { Dialog };
    static props = { close: Function, details: Object };
    static template = xml`
        <Dialog title="'Stock insuficiente'" size="'md'">
            <h4 class="fw-bold mb-1" t-esc="props.details.product"/>
            <p class="text-muted mb-3">Esta venta dejaría el stock por debajo del mínimo.</p>
            <dl class="bg-light border rounded-3 p-3 mb-0">
                <div class="d-flex justify-content-between gap-2 mb-2">
                    <dt class="fw-normal">Disponible</dt>
                    <dd class="fw-bold text-end mb-0"><t t-esc="props.details.available"/> <t t-esc="props.details.unit"/></dd>
                </div>
                <div class="d-flex justify-content-between gap-2 mb-2">
                    <dt class="fw-normal">Solicitado</dt>
                    <dd class="fw-bold text-end mb-0"><t t-esc="props.details.requested"/> <t t-esc="props.details.unit"/></dd>
                </div>
                <div class="d-flex justify-content-between gap-2 border-top pt-2">
                    <dt class="fw-normal">Stock mínimo</dt>
                    <dd class="fw-bold text-end mb-0"><t t-esc="props.details.minimum"/> <t t-esc="props.details.unit"/></dd>
                </div>
            </dl>
            <t t-set-slot="footer">
                <button type="button" class="btn btn-primary ms-auto" t-on-click="props.close">Entendido</button>
            </t>
        </Dialog>`;
}

function stockQuantities(lines) {
    const quantities = {};
    for (const { product_id: product, qty } of lines) {
        if (product.is_storable && qty > 0) {
            quantities[product.id] = (quantities[product.id] || 0) + qty;
        }
    }
    return quantities;
}

patch(PosStore.prototype, {
    async checkPresentationStock(quantities) {
        if (!this.config.presentation_pos_stock_enabled || !Object.keys(quantities).length) {
            return true;
        }
        let message;
        try {
            message = await this.data.call("pos.session", "check_presentation_pos_stock", [
                [this.session.id],
                quantities,
            ]);
        } catch {
            message = _t("No se pudo verificar el stock. Compruebe la conexión con Odoo e inténtelo de nuevo.");
        }
        if (message) {
            if (typeof message === "string") {
                this.dialog.add(AlertDialog, { title: _t("Stock insuficiente"), body: message });
            } else {
                this.dialog.add(InsufficientStockDialog, { details: message });
            }
            return false;
        }
        return true;
    },

    async checkPresentationQuantity(order, product, qty, previousQty = 0) {
        if (!this.config.presentation_pos_stock_enabled || !product.is_storable) {
            return true;
        }
        const ordered = stockQuantities(order.lines);
        return this.checkPresentationStock({ [product.id]: (ordered[product.id] || 0) - previousQty + qty });
    },

    async addLineToOrder(vals, order, opts = {}, configure = true) {
        if (!this.config.presentation_pos_stock_enabled) {
            return super.addLineToOrder(vals, order, opts, configure);
        }

        // Native configuration resolves the actual variant, weight, packaging
        // and combo contents. Validate the resulting quantities before accepting them.
        this.presentationStockMutex ??= new Mutex();
        return this.presentationStockMutex.exec(async () => {
            const before = stockQuantities(order.lines);
            const snapshot = new Map(order.lines.map((line) => [
                line.uuid,
                { qty: line.qty, price: line.price_unit, lots: [...line.pack_lot_ids] },
            ]));
            const previousNote = order.general_note;
            const line = await super.addLineToOrder(vals, order, opts, configure);
            if (!line) {
                return line;
            }
            const increased = Object.fromEntries(Object.entries(stockQuantities(order.lines)).filter(
                ([productId, qty]) => qty > (before[productId] || 0)
            ));
            if (await this.checkPresentationStock(increased)) {
                return line;
            }

            const previous = snapshot.get(line.uuid);
            if (previous) {
                line.set_quantity(previous.qty, true);
                line.set_unit_price(previous.price);
                const addedLots = line.pack_lot_ids.filter((lot) => !previous.lots.includes(lot));
                if (addedLots.length) {
                    line.update({ pack_lot_ids: [["unlink", ...addedLots]] });
                }
            } else {
                order.removeOrderline(line);
                order.general_note = previousNote;
            }
            order.recomputeOrderData();
            return;
        });
    },
});

patch(PaymentScreen.prototype, {
    async _isOrderValid(isForceValidate) {
        return (await super._isOrderValid(isForceValidate)) &&
            this.pos.checkPresentationStock(stockQuantities(this.currentOrder.lines));
    },
});
