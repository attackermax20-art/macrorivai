package com.macroribai.android.ui;
import android.graphics.Bitmap;

final class GameDraft {
    private static Bitmap frame;
    static synchronized void set(Bitmap next) { if(frame!=null) frame.recycle(); frame=next; }
    static synchronized Bitmap take() { Bitmap result=frame; frame=null; return result; }
}
