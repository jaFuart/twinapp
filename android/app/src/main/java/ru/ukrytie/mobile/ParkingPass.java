package ru.ukrytie.mobile;

import android.app.Activity;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.pdf.PdfDocument;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.ParcelFileDescriptor;
import android.print.PageRange;
import android.print.PrintAttributes;
import android.print.PrintDocumentAdapter;
import android.print.PrintDocumentInfo;
import android.print.PrintManager;
import android.print.pdf.PrintedPdfDocument;
import android.view.View;

import java.io.IOException;
import java.io.OutputStream;

/** The preview, PDF and print service share the same 110 x 60 mm vector artwork. */
@android.annotation.SuppressLint("ViewConstructor") // Created only with an authenticated card, never inflated.
final class ParkingPass extends View {
    private static final String NAME = "Твин · Парковка";
    private static final float POINTS_PER_MM = 72f / 25.4f;
    private final ParkingData.Card card;

    ParkingPass(Context context, ParkingData.Card card) {
        super(context);
        this.card = card;
        setContentDescription("QR-код для связи с водителем · " + card.domain);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
    }

    @Override protected void onMeasure(int widthSpec, int heightSpec) {
        int width = MeasureSpec.getSize(widthSpec);
        setMeasuredDimension(width, Math.round(width * 300f / 550f));
    }

    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        canvas.save();
        float scale = getWidth() / 550f;
        canvas.scale(scale, scale);
        art(canvas, card);
        canvas.restore();
    }

    private static void art(Canvas c, ParkingData.Card card) {
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setColor(0xff6040c8);
        c.drawRoundRect(0, 0, 550, 300, 26, 26, p);
        c.save();
        Path clip = new Path();
        clip.addRoundRect(0, 0, 550, 300, 26, 26, Path.Direction.CW);
        c.clipPath(clip);
        c.rotate(32, 330, 150);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeWidth(38);
        p.setColor(0x13ffffff);
        c.drawRoundRect(232, -120, 502, 395, 129, 129, p);
        c.drawRoundRect(330, -135, 600, 380, 129, 129, p);
        c.restore();
        p.setStrokeWidth(4);
        p.setColor(0xaaffffff);
        c.drawRoundRect(30, 34, 54, 59, 9, 9, p);
        p.setColor(Color.WHITE);
        c.drawRoundRect(45, 34, 69, 59, 9, 9, p);
        p.setStyle(Paint.Style.FILL);
        p.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        p.setTextSize(23);
        c.drawText(NAME, 81, 55, p);
        p.setTypeface(Typeface.SERIF);
        p.setTextSize(39);
        c.drawText("Связаться", 29, 130, p);
        c.drawText("с водителем", 29, 174, p);
        p.setTypeface(Typeface.SANS_SERIF);
        p.setTextSize(18);
        c.drawText("Наведите камеру на QR", 31, 236, p);
        p.setTextSize(17);
        c.drawText(card.domain, 31, 262, p);
        c.drawRoundRect(283, 31, 521, 269, 18, 18, p);
        p.setColor(0xff19152a);
        p.setAntiAlias(false);
        float unit = 232f / card.qr.length;
        Path ink = new Path();
        for (int y = 0; y < card.qr.length; y++) {
            String row = card.qr[y];
            int x = 0;
            while (x < row.length()) {
                if (row.charAt(x) == '0') { x++; continue; }
                int left = x;
                while (x < row.length() && row.charAt(x) == '1') x++;
                ink.addRect(286 + left * unit, 34 + y * unit, 286 + x * unit, 34 + (y + 1) * unit, Path.Direction.CW);
            }
        }
        c.drawPath(ink, p);
    }

    private static void page(PdfDocument doc, PdfDocument.Page page, ParkingData.Card card) {
        try {
            Canvas canvas = page.getCanvas();
            RectF content = new RectF(page.getInfo().getContentRect());
            float scale = Math.min(POINTS_PER_MM / 5f, Math.min(content.width()/550, content.height()/300));
            canvas.translate((content.width() - 550 * scale) / 2f, Math.min(10 * POINTS_PER_MM,
                    Math.max(0, (content.height() - 300 * scale) / 2f)));
            canvas.scale(scale, scale);
            art(canvas, card);
        } finally { doc.finishPage(page); }
    }

    static void export(OutputStream destination, ParkingData.Card card) throws IOException {
        PdfDocument doc = new PdfDocument();
        try {
            page(doc, doc.startPage(new PdfDocument.PageInfo.Builder(595, 842, 1).create()), card);
            doc.writeTo(destination);
        } finally { doc.close(); }
    }

    static void print(Activity activity, ParkingData.Card card) {
        PrintManager manager = activity.getSystemService(PrintManager.class);
        if (manager == null) throw new IllegalStateException("Нет службы печати");
        Context context = activity.getApplicationContext();
        manager.print(NAME, new PrintDocumentAdapter() {
            private PrintAttributes attributes;

            @Override public void onLayout(PrintAttributes previous, PrintAttributes next,
                    CancellationSignal cn, LayoutResultCallback result, Bundle extras) {
                if (cn.isCanceled()) { result.onLayoutCancelled(); return; }
                attributes = next;
                result.onLayoutFinished(new PrintDocumentInfo.Builder("Twin-Parking.pdf")
                        .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT).setPageCount(1).build(),
                        !next.equals(previous));
            }

            @Override public void onWrite(PageRange[] pages, ParcelFileDescriptor fd, CancellationSignal cn,
                                           WriteResultCallback result) {
                final PrintAttributes settings = attributes;
                new Thread(() -> {
                    try (OutputStream out = new ParcelFileDescriptor.AutoCloseOutputStream(fd)) {
                        if (cn.isCanceled()) { result.onWriteCancelled(); return; }
                        boolean requested = false;
                        for (PageRange range : pages) if (range.getStart() == 0) requested = true;
                        if (!requested) { result.onWriteFinished(new PageRange[0]); return; }
                        PrintedPdfDocument doc = new PrintedPdfDocument(context, settings);
                        try {
                            page(doc, doc.startPage(0), card);
                            if (!cn.isCanceled()) doc.writeTo(out);
                        } finally { doc.close(); }
                    } catch (IOException | RuntimeException error) {
                        if (cn.isCanceled()) result.onWriteCancelled();
                        else result.onWriteFailed("Не удалось подготовить карточку.");
                        return;
                    }
                    if (cn.isCanceled()) result.onWriteCancelled();
                    else result.onWriteFinished(new PageRange[]{new PageRange(0, 0)});
                }, "twin-parking-print").start();
            }
        }, new PrintAttributes.Builder().setMediaSize(PrintAttributes.MediaSize.ISO_A4)
                .setColorMode(PrintAttributes.COLOR_MODE_COLOR).build());
    }
}
