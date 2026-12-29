"""Genera 3 PDFs normativos contables/fiscales multi-página para pruebas locales de DocCopilot.

Usa PDF 1.4 estándar con fuente Helvetica en WinAnsiEncoding para que todos los
caracteres en español (á, é, í, ó, ú, ñ, ¿, ¡, %) se extraigan limpiamente con pypdf.
"""

from pathlib import Path
import textwrap


def _pdf_escape(text: str) -> bytes:
    encoded = text.encode("cp1252", errors="replace")
    out = bytearray()
    for b in encoded:
        if b in (ord("\\"), ord("("), ord(")")):
            out.append(ord("\\"))
        out.append(b)
    return bytes(out)


def build_pdf(pages: list[tuple[str, list[str]]], output_path: Path) -> None:
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # 1: Catalog (placeholder), 2: Pages (placeholder), 3: Font Regular, 4: Font Bold
    catalog_id = add_obj(b"")
    pages_id = add_obj(b"")
    font_reg_id = add_obj(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    font_bold_id = add_obj(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )

    page_ids: list[int] = []
    total_pages = len(pages)

    for page_idx, (title, paragraphs) in enumerate(pages, start=1):
        commands: list[bytes] = []
        y = 755

        # Header
        commands.append(b"BT /F2 13 Tf 50 755 Td (" + _pdf_escape(title) + b") Tj ET")
        y -= 24

        for para in paragraphs:
            is_heading = para.startswith("## ")
            if is_heading:
                y -= 8
                text = para[3:]
                font = b"/F2 11 Tf"
                line_height = 16
                wrapped = textwrap.wrap(text, width=82)
            else:
                font = b"/F1 10 Tf"
                line_height = 14
                wrapped = textwrap.wrap(para, width=88)

            for line in wrapped:
                if y < 65:
                    break
                commands.append(
                    b"BT "
                    + font
                    + f" 50 {y} Td (".encode("ascii")
                    + _pdf_escape(line)
                    + b") Tj ET"
                )
                y -= line_height
            y -= 8

        footer = (
            f"DocCopilot — Documento de referencia educativa | Página {page_idx} de {total_pages}"
        )
        commands.append(b"BT /F1 8 Tf 50 36 Td (" + _pdf_escape(footer) + b") Tj ET")

        stream_data = b"\n".join(commands)
        content_id = add_obj(
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream"
        )
        page_id = add_obj(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R "
                f"/MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font_reg_id} 0 R /F2 {font_bold_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    )
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    # Assemble PDF with xref table
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("ascii"))
        buf.extend(obj)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    buf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(bytes(buf))


DOCUMENTS: dict[str, list[tuple[str, list[str]]]] = {
    "guia_iva_y_facturacion.pdf": [
        (
            "Guía Práctica de IVA y Normativa de Facturación — Página 1",
            [
                "## Capítulo I: Hecho Imponible y Alícuotas del IVA",
                "Artículo 1. El Impuesto al Valor Agregado (IVA) grava la enajenación de bienes muebles, la prestación de servicios independientes y la importación de bienes, aplicable en todo el territorio nacional por contribuyentes ordinarios y formales.",
                "Artículo 27. Alícuota Impositiva General: La alícuota general aplicable a la base imponible correspondiente es del dieciséis por ciento (16%). Para exportaciones de bienes muebles y servicios prestados al exterior aplica una alícuota del cero por ciento (0%).",
                "Artículo 27 (Parágrafo Único). Alícuota Adicional de Consumo Suntuario: Para bienes y servicios clasificados como de consumo suntuario (vehículos de lujo, aeronaves privadas, embarcaciones recreativas y joyería de alto valor) se aplica una alícuota adicional del quince por ciento (15%) sobre la alícuota general.",
                "Artículo 28. La base imponible en las ventas de bienes muebles será el precio facturado del bien, siempre que no sea menor del precio corriente en el mercado, incluyendo gastos de transporte, embalaje y comisiones facturadas al comprador.",
            ],
        ),
        (
            "Guía Práctica de IVA y Normativa de Facturación — Página 2",
            [
                "## Capítulo II: Exenciones del Impuesto (Artículo 18 y Artículo 19)",
                "Artículo 18. Están exentas del IVA las transferencias de alimentos y productos básicos para el consumo humano de la cesta alimentaria, incluyendo arroz, harina de maíz precocida, pan, pastas alimenticias, huevos de gallina, carne de pollo y res en estado natural, leche pasteurizada, queso blanco y medicamentos de uso humano.",
                "Artículo 18 (Numeral 4). También se encuentran exentos los libros, diarios, periódicos y el papel destinado a sus ediciones, así como el maíz utilizado en la elaboración de alimentos para consumo humano.",
                "Artículo 19. Están exentos del impuesto los servicios de transporte terrestre y acuático nacional de pasajeros, los servicios educativos prestados por instituciones inscritas o registradas ante el Ministerio de Educación, y los servicios médico-asistenciales y odontológicos prestados por entes públicos o privados autorizados.",
                "Nota Contable: Las operaciones exentas deben registrarse obligatoriamente en el Libro de Ventas en columna separada bajo la denominación 'Ventas Internas No Gravadas o Exentas' para cuadrar la declaración mensual.",
            ],
        ),
        (
            "Guía Práctica de IVA y Normativa de Facturación — Página 3",
            [
                "## Capítulo III: Requisitos de Facturación (Providencia SNAT/2011/0071)",
                "Artículo 13 (Providencia SNAT/2011/0071). Toda factura emitida sobre formato libre o máquina fiscal debe contener: denominación 'Factura', numeración consecutiva y única, número de control preimpreso (en formatos y formas libres), fecha de emisión, nombre o razón social y RIF del emisor, nombre o razón social y RIF del adquirente, descripción detallada de los bienes o servicios, precio unitario, subtotal, discriminación de la alícuota del IVA (16%) y monto total a pagar.",
                "Artículo 15. Cuando la operación se exprese en moneda extranjera (divisas), la factura deberá mostrar obligatoriamente el equivalente en moneda nacional (bolívares) utilizando el tipo de cambio oficial publicado por el Banco Central vigente a la fecha de emisión.",
                "Artículo 22. Notas de Débito y Notas de Crédito: Deben emitirse únicamente para ajustar facturas previamente emitidas por devoluciones, descuentos posteriores o errores de facturación, haciendo referencia explícita al número de factura original, fecha y monto ajustado.",
                "Conservación Documental: Los contribuyentes deben conservar las copias de facturas, comprobantes de retención y libros auxiliares en forma ordenada por un lapso mínimo de seis (6) años conforme al Código Orgánico Tributario.",
            ],
        ),
        (
            "Guía Práctica de IVA y Normativa de Facturación — Página 4",
            [
                "## Capítulo IV: Retenciones de IVA y Libros Obligatorios",
                "Providencia SNAT/2015/0049 (Agentes de Retención). Los sujetos pasivos calificados como Contribuyentes Especiales deben retener el IVA cuando compren bienes muebles o reciban servicios de proveedores contribuyentes ordinarios.",
                "Porcentaje de Retención Estándar: El porcentaje general de retención es del setenta y cinco por ciento (75%) del impuesto causado en la factura. Se aplica retención del cien por ciento (100%) cuando el monto del impuesto no esté discriminado en la factura, cuando la factura no cumpla con los requisitos formales de la Providencia SNAT/2011/0071, o cuando el proveedor no esté inscrito o tenga el RIF inactivo en el portal fiscal.",
                "Entrega del Comprobante de Retención: El agente de retención está obligado a entregar el comprobante de retención al proveedor a más tardar dentro de los primeros dos (2) días hábiles del período de imposición siguiente.",
                "Declaración y Enteramiento: Los contribuyentes ordinarios declaran el IVA mensualmente dentro de los primeros quince (15) días continuos del mes siguiente. Los Contribuyentes Especiales declaran y enteran las retenciones de forma quincenal según el calendario anual publicado por la Administración Tributaria según el último dígito del RIF.",
            ],
        ),
    ],
    "guia_igtf_divisas.pdf": [
        (
            "Normativa del Impuesto a las Grandes Transacciones Financieras (IGTF) — Página 1",
            [
                "## Capítulo I: Objeto, Sujetos Pasivos y Hecho Imponible",
                "Artículo 3. El Impuesto a las Grandes Transacciones Financieras (IGTF) grava los débitos en cuentas bancarias efectuados por Contribuyentes Especiales, así como los pagos realizados en moneda distinta a la de curso legal en el país (divisas en efectivo, transferencias internacionales en dólares o euros, Zelle y criptoactivos no soberanos) sin mediación de instituciones financieras nacionales.",
                "Artículo 4 (Sujetos Pasivos). Son contribuyentes del IGTF: (1) Las personas jurídicas y entidades económicas sin personalidad jurídica calificadas como Sujetos Pasivos Especiales por los débitos en sus cuentas bancarias y cancelación de deudas sin mediación bancaria; (2) Las personas naturales, jurídicas y entidades sin personalidad jurídica por los pagos realizados en divisas o criptoactivos distintos al bolívar ante Sujetos Pasivos Especiales designados como agentes de percepción.",
                "Artículo 13 (Alícuota Aplicable). Para los pagos realizados en moneda extranjera (divisas) o criptoactivos distintos a los emitidos por el Estado, la alícuota fijada es del tres por ciento (3%) sobre el monto pagado en divisas. Nota: Para transacciones en bolívares realizadas por Contribuyentes Especiales en el sistema bancario nacional aplica la alícuota vigente establecida por decreto (históricamente 2% y posteriormente ajustada a 0% para débitos en bolívares según decreto ejecutivo de fomento productivo).",
            ],
        ),
        (
            "Normativa del Impuesto a las Grandes Transacciones Financieras (IGTF) — Página 2",
            [
                "## Capítulo II: Exenciones y Base de Cálculo del IGTF",
                "Artículo 8 (Exenciones). Están exentos del pago del IGTF: la República y demás entes político-territoriales; el Banco Central; el primer endoso que se realice en cheques y valores; las operaciones de compraventa de títulos valores emitidos o avalados por la República; los pagos de nómina y pensiones en moneda nacional; y las remesas enviadas desde el exterior a través de instituciones autorizadas.",
                "Base Imponible Mixta (Pago Parcial en Divisas): Cuando un cliente paga una factura de forma mixta (por ejemplo, parte en bolívares por punto de venta y parte en dólares en efectivo), la alícuota del 3% del IGTF se calcula ÚNICAMENTE sobre la porción efectivamente pagada en divisas, nunca sobre la porción pagada en bolívares.",
                "Ejemplo Numérico de Facturación Mixta: En una venta con subtotal 100 USD + IVA 16% (16 USD) = Total 116 USD. Si el cliente paga 50 USD en efectivo y el equivalente de 66 USD en bolívares, el IGTF (3%) aplica exclusivamente sobre los 50 USD en divisas, generando 1,50 USD de IGTF.",
                "Criterio Contable: El IGTF no forma parte de la base imponible del IVA ni genera crédito fiscal compensable; para el comprador se registra como un gasto no deducible a efectos del Impuesto Sobre la Renta (ISLR) conforme al Artículo 18 de la Ley de IGTF.",
            ],
        ),
        (
            "Normativa del Impuesto a las Grandes Transacciones Financieras (IGTF) — Página 3",
            [
                "## Capítulo III: Percepción en Máquina Fiscal y Declaración Quincenal",
                "Providencia SNAT/2022/000013 (Agentes de Percepción). Los Sujetos Pasivos Especiales designados como agentes de percepción deben adecuar sus máquinas fiscales o sistemas de facturación para reflejar en línea separada el monto percibido por concepto de IGTF (3%) indicando la base imponible en divisas y el equivalente en bolívares.",
                "Devoluciones y Anulaciones: Si el cliente realiza una devolución total o parcial de una compra pagada en divisas dentro del mismo período quincenal, el agente de percepción debe emitir la Nota de Crédito correspondiente y reintegrar el monto del IGTF percibido en exceso.",
                "Calendario de Declaración y Pago: La declaración y enteramiento del IGTF percibido se realiza con frecuencia quincenal a través del portal fiscal, siguiendo las fechas del calendario de Sujetos Pasivos Especiales según el terminal del número de RIF.",
                "Sanciones por Incumplimiento: No percibir el impuesto estando obligado, o enterarlo fuera de plazo, acarrea multas calculadas en veces el tipo de cambio oficial de la moneda de mayor valor publicada por el Banco Central, además de intereses moratorios y riesgo de cierre temporal del establecimiento.",
            ],
        ),
    ],
    "guia_nomina_y_obligaciones_laborales.pdf": [
        (
            "Guía de Nómina, Prestaciones Sociales y Aportes Parafiscales — Página 1",
            [
                "## Capítulo I: Salario Integral y Garantía de Prestaciones Sociales (LOTTT)",
                "Artículo 104 (Salario Normal vs. Salario Integral). El salario normal comprende las remuneraciones regulares y permanentes percibidas por el trabajador por la prestación de su servicio. El salario integral se utiliza para el cálculo de prestaciones sociales e incluye el salario normal más las alícuotas diarias de utilidades y de bono vacacional.",
                "Artículo 142 (Garantía de Prestaciones Sociales). El patrono depositará a cada trabajador por concepto de garantía de prestaciones sociales el equivalente a quince (15) días cada trimestre, calculado con base al último salario integral devengado. Este derecho se adquiere desde el inicio del trimestre.",
                "Días Adicionales por Antigüedad (Artículo 142, Literal b): Después del primer año de servicio, el patrono depositará adicionalmente dos (2) días de salario integral por cada año de servicio, acumulativos hasta un máximo de treinta (30) días adicionales.",
                "Cálculo Retroactivo al Egreso (Artículo 142, Literal c): Cuando la relación de trabajo termine por cualquier causa, se calcularán las prestaciones sociales con base a treinta (30) días por cada año de servicio o fracción superior a los seis (6) meses, calculada al último salario integral. El trabajador recibirá el monto que resulte MAYOR entre el acumulado trimestral (garantía + días adicionales) y el cálculo retroactivo.",
            ],
        ),
        (
            "Guía de Nómina, Prestaciones Sociales y Aportes Parafiscales — Página 2",
            [
                "## Capítulo II: Vacaciones, Bono Vacacional y Utilidades",
                "Artículo 190 (Vacaciones Anuales). Cuando el trabajador cumpla un (1) año de trabajo ininterrumpido disfrutará de un período de vacaciones remuneradas de quince (15) días hábiles. Los años sucesivos tendrá derecho además a un (1) día adicional remunerado por cada año de servicio, hasta un máximo de quince (15) días hábiles adicionales (tope total de 30 días hábiles).",
                "Artículo 192 (Bono Vacacional). Al momento de disfrutar sus vacaciones, el patrono pagará al trabajador una bonificación especial equivalente a un mínimo de quince (15) días de salario normal más un (1) día adicional por cada año de servicio hasta un total máximo de treinta (30) días de salario normal.",
                "Artículo 131 (Participación en los Beneficios / Utilidades). Las entidades de trabajo deberán distribuir entre todos sus trabajadores por lo menos el quince por ciento (15%) de los beneficios líquidos obtenidos al fin de su ejercicio anual. Esta obligación tiene como límite mínimo el equivalente al salario de treinta (30) días y como límite máximo el equivalente al salario de cuatro (4) meses (120 días).",
                "Anticipo de Utilidades (Artículo 132): Dentro de los primeros quince (15) días del mes de diciembre de cada año, las empresas deben pagar una bonificación de fin de año de al menos treinta (30) días de salario imputable a la participación en los beneficios.",
            ],
        ),
        (
            "Guía de Nómina, Prestaciones Sociales y Aportes Parafiscales — Página 3",
            [
                "## Capítulo III: Aportes Parafiscales y Retenciones de Nómina",
                "Seguro Social Obligatorio (IVSS): El aporte patronal varía según el nivel de riesgo de la empresa: Riesgo Mínimo 9%, Riesgo Medio 10% y Riesgo Máximo 11% del salario cotizable (con tope de cinco salarios mínimos). La retención al trabajador es del cuatro por ciento (4%).",
                "Régimen Prestacional de Empleo (RPE / Paro Forzoso): El aporte patronal corresponde al dos por ciento (2%) y la retención al trabajador es del cero coma cinco por ciento (0,5%) sobre el salario cotizable.",
                "Fondo de Ahorro Obligatorio para la Vivienda (FAOV / BANAVIH): Se calcula sobre el salario integral mensual sin tope. El aporte patronal es del dos por ciento (2%) y la retención al trabajador es del uno por ciento (1%). Debe declararse y pagarse dentro de los primeros cinco (5) días hábiles de cada mes.",
                "INCES (Formación Técnica): Aplica a entidades de trabajo del sector privado que empleen cinco (5) o más trabajadores. El aporte patronal es del dos por ciento (2%) del salario normal pagado trimestralmente, y la retención al trabajador es del cero coma cinco por ciento (0,5%) aplicable únicamente sobre las utilidades anuales pagadas.",
            ],
        ),
        (
            "Guía de Nómina, Prestaciones Sociales y Aportes Parafiscales — Página 4",
            [
                "## Capítulo IV: Cierre Mensual de Nómina y Control Interno Contable",
                "Asiento Contable de Provisiones Mensuales: Para reflejar fielmente los pasivos laborales bajo normas contables (VEN-NIF / NIIF para PYMES), cada cierre mensual debe provisionar: (1) garantía de prestaciones sociales (5 días mensuales), (2) alícuota mensual de vacaciones y bono vacacional, (3) alícuota mensual de utilidades y (4) intereses mensuales sobre prestaciones sociales según la tasa publicada por el Banco Central.",
                "Plazo de Pago de Liquidación Laboral (Artículo 142, Literal f): El pago de las prestaciones sociales al finalizar la relación de trabajo debe efectuarse dentro de los cinco (5) días siguientes a la terminación del vínculo laboral. El retraso genera intereses de mora a la tasa activa fijada por el Banco Central.",
                "Recibo de Pago Obligatorio (Artículo 106): El patrono está obligado a entregar un recibo de pago detallado en cada período (quincenal o mensual) indicando asignaciones, deducciones (IVSS, RPE, FAOV, ISLR retenido) y neto a pagar, conservando constancia firmada o acuse digital verificable.",
            ],
        ),
    ],
}


def main() -> None:
    out_dir = Path("/home/danielcastellano/Cloud/doc-copilot/data/sample_pdfs")
    for filename, pages in DOCUMENTS.items():
        target = out_dir / filename
        build_pdf(pages, target)
        print(f"Generated {target} ({len(pages)} pages, {target.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
