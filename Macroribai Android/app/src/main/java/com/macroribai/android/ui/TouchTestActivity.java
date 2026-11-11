package com.macroribai.android.ui;

import android.app.Activity;
import android.os.Bundle;
import android.graphics.*;
import android.view.*;
import android.widget.*;
import com.macroribai.android.core.*;
import com.macroribai.android.service.*;
import java.util.*;

/** Receives real injected MotionEvents, so a queued gesture alone cannot claim a pass. */
public final class TouchTestActivity extends Activity {
    private TouchCanvas canvas;
    @Override public void onCreate(Bundle state) {
        super.onCreate(state); FloatingControls.hide();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        LinearLayout root=Ui.column(this); Ui.title(root,"Touch accuracy test");
        Ui.body(root,"This test touches only this canvas. Expected: tap at 1, hold at 2, then drag 3 → 4. Green lines show actual received touches.");
        Ui.button(root,"Run tap + hold + drag",() -> {
            MacroAccessibilityService service=MacroAccessibilityService.instance();
            if(service==null) { Toast.makeText(this,"Enable Macroribai Accessibility first",Toast.LENGTH_LONG).show(); return; }
            canvas.reset(); int[] loc=new int[2]; canvas.getLocationOnScreen(loc);
            Viewport region=new Viewport(loc[0],loc[1],canvas.getWidth(),canvas.getHeight());
            service.play(List.of(GestureStep.tap(.2,.3),GestureStep.hold(.5,.3,900),
                GestureStep.drag(List.of(new PointN(.2,.7),new PointN(.5,.7),new PointN(.8,.7)),1200)),region,getPackageName());
        });
        Ui.button(root,"Stop",() -> { if(MacroAccessibilityService.instance()!=null) MacroAccessibilityService.instance().stopPlayback(); });
        canvas=new TouchCanvas(); root.addView(canvas,new LinearLayout.LayoutParams(-1,0,1)); Ui.attach(this,root);
    }
    @Override protected void onPause() { super.onPause(); if(MacroAccessibilityService.instance()!=null) MacroAccessibilityService.instance().stopPlayback(); }
    private final class TouchCanvas extends View {
        private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG); private final List<Path> trails=new ArrayList<>();
        private Path current; private long downAt; private int ups=0; private String result="Ready";
        private float startX,startY,lastX,lastY; private boolean tapOk,holdOk,dragOk;
        TouchCanvas() { super(TouchTestActivity.this); setBackgroundColor(Color.WHITE); }
        void reset() { trails.clear(); ups=0; tapOk=holdOk=dragOk=false; result="Waiting for actual touches…"; invalidate(); }
        @Override public boolean onTouchEvent(MotionEvent e) {
            float x=e.getX(),y=e.getY();
            if(e.getActionMasked()==MotionEvent.ACTION_DOWN) { current=new Path(); current.moveTo(x,y); trails.add(current); downAt=e.getEventTime();startX=x;startY=y; }
            else if(e.getActionMasked()==MotionEvent.ACTION_MOVE && current!=null) current.lineTo(x,y);
            else if(e.getActionMasked()==MotionEvent.ACTION_UP) {
                long duration=e.getEventTime()-downAt; ups++;
                float nx=startX/getWidth(),ny=startY/getHeight(),ex=x/getWidth(),ey=y/getHeight();
                if(ups==1) tapOk=Math.hypot(nx-.2,ny-.3)<.07 && duration<350;
                if(ups==2) holdOk=Math.hypot(nx-.5,ny-.3)<.07 && duration>=650;
                if(ups==3) dragOk=Math.hypot(nx-.2,ny-.7)<.07 && Math.hypot(ex-.8,ey-.7)<.07 && duration>=900;
                result="Received "+ups+" gesture(s) · last "+duration+" ms";
                if(ups>=3) { result=(tapOk&&holdOk&&dragOk?"PASS":"CHECK ALIGNMENT")+" · Tap "+tapOk+" · Hold "+holdOk+" · Drag "+dragOk; SessionState.log("Touch canvas: "+result); }
                current=null;
            } else if(e.getActionMasked()==MotionEvent.ACTION_CANCEL) { result="Touch cancelled"; current=null; }
            lastX=x;lastY=y; invalidate(); return true;
        }
        @Override protected void onDraw(Canvas c) {
            super.onDraw(c); p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(Ui.dp(this.getContext(),2));p.setColor(0xff94a3b8);
            double[][] targets={{.2,.3},{.5,.3},{.2,.7},{.8,.7}};
            for(int i=0;i<targets.length;i++) { float x=(float)targets[i][0]*getWidth(),y=(float)targets[i][1]*getHeight();c.drawCircle(x,y,Ui.dp(getContext(),20),p);p.setStyle(Paint.Style.FILL);p.setTextSize(Ui.dp(getContext(),18));c.drawText(""+(i+1),x-5,y+6,p);p.setStyle(Paint.Style.STROKE); }
            p.setColor(0xff00bd68);p.setStrokeWidth(Ui.dp(getContext(),4));for(Path path:trails)c.drawPath(path,p);
            p.setStyle(Paint.Style.FILL);c.drawCircle(lastX,lastY,Ui.dp(getContext(),7),p);p.setColor(Ui.INK);p.setTextSize(Ui.dp(getContext(),12));
            c.drawText(result,Ui.dp(getContext(),8),Ui.dp(getContext(),24),p);
        }
    }
}
