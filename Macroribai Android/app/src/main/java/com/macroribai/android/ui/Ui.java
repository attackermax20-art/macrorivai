package com.macroribai.android.ui;

import android.app.Activity;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.view.*;
import android.widget.*;

final class Ui {
    static final int INK=0xff1f2937, MUTED=0xff64748b, TEAL=0xff069f9f, BG=0xfff4f6f8;
    static int dp(Context c,int n) { return Math.round(n*c.getResources().getDisplayMetrics().density); }
    static LinearLayout column(Context c) { LinearLayout v=new LinearLayout(c); v.setOrientation(LinearLayout.VERTICAL); return v; }
    static TextView text(Context c,String s,int sp,int color) { TextView t=new TextView(c); t.setText(s); t.setTextSize(sp); t.setTextColor(color); t.setPadding(0,dp(c,5),0,dp(c,5)); return t; }
    static void title(LinearLayout parent,String s) { TextView t=text(parent.getContext(),s,22,INK); t.setTypeface(null,Typeface.BOLD); parent.addView(t); }
    static void body(LinearLayout parent,String s) { parent.addView(text(parent.getContext(),s,14,MUTED)); }
    static Button button(LinearLayout parent,String s,Runnable click) {
        Context c=parent.getContext(); Button b=new Button(c); b.setText(s); b.setAllCaps(false); b.setTextColor(TEAL);
        b.setOnClickListener(v -> click.run()); parent.addView(b,new LinearLayout.LayoutParams(-1,-2)); return b;
    }
    static LinearLayout card(LinearLayout parent) {
        Context c=parent.getContext(); LinearLayout box=column(c); box.setPadding(dp(c,16),dp(c,12),dp(c,16),dp(c,12));
        GradientDrawable bg=new GradientDrawable(); bg.setColor(Color.WHITE); bg.setCornerRadius(dp(c,16)); box.setBackground(bg);
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2); lp.setMargins(0,dp(c,8),0,dp(c,8)); parent.addView(box,lp); return box;
    }
    static void attach(Activity a,View content) {
        content.setBackgroundColor(BG);
        content.setOnApplyWindowInsetsListener((v,insets) -> {
            android.graphics.Insets i=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
            v.setPadding(i.left+dp(a,12),i.top+dp(a,8),i.right+dp(a,12),i.bottom+dp(a,8)); return insets;
        });
        a.setContentView(content); content.requestApplyInsets();
    }
}
