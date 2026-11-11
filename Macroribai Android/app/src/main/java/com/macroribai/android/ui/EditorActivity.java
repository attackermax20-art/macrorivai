package com.macroribai.android.ui;

import android.app.*;
import android.os.*;
import android.graphics.*;
import android.view.*;
import android.widget.*;
import com.macroribai.android.core.*;
import com.macroribai.android.data.AttackStore;
import java.util.*;

/** Explicit gesture authoring on a captured image. Does not intercept natural gameplay touches. */
public final class EditorActivity extends Activity {
    private Bitmap frame;
    private EditorCanvas canvas;
    private Viewport viewport;
    private final List<GestureStep> steps=new ArrayList<>();
    private EditText name,duration,delay;
    private TextView summary;
    private String mode="Calibrate";
    private boolean previewing;
    private long previewAt;
    private final Handler handler=new Handler(Looper.getMainLooper());
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        frame=GameDraft.take();
        String editName=getIntent().getStringExtra("attack_name");
        AttackStore.Attack selected=null;
        for(AttackStore.Attack a:AttackStore.load(this))if(a.name.equals(editName))selected=a;
        if(selected!=null) {
            // An existing attack and its image are one calibrated pair. A new
            // capture may have different bars, orientation or camera geometry.
            if(frame!=null) {frame.recycle();frame=null;}
            frame=AttackStore.preview(this,selected.name);
            viewport=selected.viewport;steps.addAll(selected.steps);mode="Tap";
            if(frame==null) {
                try {
                    frame=Bitmap.createBitmap(selected.displayWidth,selected.displayHeight,Bitmap.Config.ARGB_8888);
                    frame.eraseColor(0xffe2e8f0);
                    toast("Saved screenshot is unavailable; showing calibrated paths on a blank image");
                } catch(OutOfMemoryError|IllegalArgumentException error) {
                    toast("Not enough memory to open this attack image");finish();return;
                }
            }
        }
        if(frame==null) { Toast.makeText(this,"Open the game and choose Capture for editor from the floating tools",Toast.LENGTH_LONG).show();finish();return; }
        if(!AttackStore.validDisplay(frame.getWidth(),frame.getHeight())) {
            toast("Capture is too large for this editor; use a display up to 8192 pixels and 20 megapixels");finish();return;
        }
        LinearLayout root=Ui.column(this);Ui.title(root,"Attack editor");
        Ui.body(root,"1. Draw the game area using Calibrate. 2. Place taps or draw drags. 3. Preview and save. No touches are sent to the game here.");
        name=new EditText(this);name.setHint("Attack name");name.setSingleLine(true);name.setText(selected==null?"My attack":selected.name);root.addView(name);
        LinearLayout options=new LinearLayout(this);
        Spinner modes=new Spinner(this);modes.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"Calibrate","Tap","Hold","Drag"}));
        modes.setSelection(mode.equals("Tap")?1:0);
        modes.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){
            public void onNothingSelected(android.widget.AdapterView<?> p){}
            public void onItemSelected(android.widget.AdapterView<?> p,View v,int position,long id){mode=new String[]{"Calibrate","Tap","Hold","Drag"}[position];updateSummary();}
        });options.addView(modes,new LinearLayout.LayoutParams(0,-2,1));
        duration=new EditText(this);duration.setInputType(2);duration.setHint("Hold/drag ms");duration.setText("1000");options.addView(duration,new LinearLayout.LayoutParams(0,-2,1));
        delay=new EditText(this);delay.setInputType(2);delay.setHint("Wait after ms");delay.setText("200");options.addView(delay,new LinearLayout.LayoutParams(0,-2,1));root.addView(options);
        summary=Ui.text(this,"",12,Ui.MUTED);root.addView(summary);
        canvas=new EditorCanvas();root.addView(canvas,new LinearLayout.LayoutParams(-1,0,1));
        LinearLayout controls=new LinearLayout(this);
        addControl(controls,"Undo",() -> {stopPreview();if(!steps.isEmpty())steps.remove(steps.size()-1);updateSummary();canvas.invalidate(); });
        addControl(controls,"Preview",() -> {stopPreview();previewing=true;previewAt=SystemClock.uptimeMillis();animatePreview();});
        addControl(controls,"Steps",this::showSteps);
        addControl(controls,"Save",this::save);
        root.addView(controls);Ui.attach(this,root);updateSummary();
    }
    private void addControl(LinearLayout parent,String label,Runnable action) {Button b=new Button(this);b.setText(label);b.setAllCaps(false);b.setTextSize(12);b.setOnClickListener(v -> action.run());parent.addView(b,new LinearLayout.LayoutParams(0,-2,1));}
    private long durationValue() {return Long.parseLong(duration.getText().toString());}
    private long delayValue() {return Long.parseLong(delay.getText().toString());}
    private int pointCount() {int count=0;for(GestureStep step:steps)count+=step.points.size();return count;}
    private void addStep(GestureStep step) {
        if(steps.size()>=AttackStore.MAX_STEPS)throw new IllegalArgumentException("Maximum 500 steps");
        if(step.points.size()>AttackStore.MAX_PATH_POINTS||pointCount()+step.points.size()>AttackStore.MAX_TOTAL_POINTS)
            throw new IllegalArgumentException("Attack path limit reached; remove or simplify an existing drag");
        steps.add(step);
    }
    private void updateSummary() { if(summary!=null)summary.setText(mode+" · "+steps.size()+" step(s) · "+(viewport==null?"Draw game area first":viewport.width+" × "+viewport.height+" calibrated")); }
    private void save() {
        if(viewport==null) {toast("Draw the game area first");return;}
        try {
            AttackStore.Attack attack=new AttackStore.Attack(name.getText().toString(),steps,viewport,frame.getWidth(),frame.getHeight());
            boolean exists=AttackStore.load(this).stream().anyMatch(a -> a.name.equals(attack.name));
            if(exists)new AlertDialog.Builder(this).setMessage("Replace the saved attack '"+attack.name+"'?").setNegativeButton("Cancel",null).setPositiveButton("Replace",(d,w)->persist(attack)).show();
            else persist(attack);
        } catch(IllegalArgumentException e){toast(e.getMessage());}
    }
    private void persist(AttackStore.Attack attack) {
        try {AttackStore.saveWithPreview(this,attack,frame);toast("Attack saved");finish();}
        catch(Exception e){toast("Save failed: "+e.getMessage());}
    }
    private void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
    private void showSteps() {
        String[] rows=new String[steps.size()];
        for(int i=0;i<steps.size();i++){GestureStep g=steps.get(i);rows[i]=(i+1)+". "+g.kind+" · "+g.durationMs+" ms · wait "+g.delayAfterMs+" ms";}
        new AlertDialog.Builder(this).setTitle("Select a step to edit timing").setItems(rows,(d,index)->editTiming(index)).setNegativeButton("Close",null).show();
    }
    private void editTiming(int index) {
        stopPreview();
        GestureStep g=steps.get(index);LinearLayout box=Ui.column(this);EditText ms=new EditText(this),wait=new EditText(this);ms.setInputType(2);wait.setInputType(2);ms.setHint("Duration ms");wait.setHint("Wait after ms");ms.setText(""+g.durationMs);wait.setText(""+g.delayAfterMs);box.addView(ms);box.addView(wait);
        new AlertDialog.Builder(this).setTitle("Step "+(index+1)).setView(box).setNegativeButton("Cancel",null).setNeutralButton("Delete",(d,w)->{steps.remove(index);updateSummary();canvas.invalidate();}).setPositiveButton("Save",(d,w)->{
            try{steps.set(index,new GestureStep(g.kind,g.points,Long.parseLong(ms.getText().toString()),Long.parseLong(wait.getText().toString())));canvas.invalidate();}catch(Exception e){toast("Duration 1–10000 ms; wait 0–60000 ms");}
        }).show();
    }
    private void stopPreview(){previewing=false;handler.removeCallbacksAndMessages(null);}
    private void animatePreview(){if(!previewing)return;canvas.invalidate();long total=steps.stream().mapToLong(g -> g.durationMs+g.delayAfterMs).sum();if(SystemClock.uptimeMillis()-previewAt>total)previewing=false;else handler.postDelayed(this::animatePreview,16);}
    @Override protected void onDestroy(){handler.removeCallbacksAndMessages(null);if(frame!=null)frame.recycle();super.onDestroy();}
    private final class EditorCanvas extends View {
        final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);final RectF imageRect=new RectF();
        float scale,offsetX,offsetY,sx,sy,ex,ey;boolean drawing;final List<PointN> draft=new ArrayList<>();
        EditorCanvas(){super(EditorActivity.this);setBackgroundColor(0xffe2e8f0);}
        void geometry(){scale=Math.min((float)getWidth()/frame.getWidth(),(float)getHeight()/frame.getHeight());offsetX=(getWidth()-frame.getWidth()*scale)/2;offsetY=(getHeight()-frame.getHeight()*scale)/2;imageRect.set(offsetX,offsetY,offsetX+frame.getWidth()*scale,offsetY+frame.getHeight()*scale);}
        float ix(float x){return(x-offsetX)/scale;}float iy(float y){return(y-offsetY)/scale;}
        PointF screen(PointN p){PixelPoint px=viewport.map(p);return new PointF(offsetX+px.x*scale,offsetY+px.y*scale);}
        @Override public boolean onTouchEvent(MotionEvent e){
            geometry();if(scale<=0)return true;
            float x=ix(e.getX()),y=iy(e.getY());int action=e.getActionMasked();
            if(action==MotionEvent.ACTION_DOWN){
                stopPreview();if(!imageRect.contains(e.getX(),e.getY()))return true;
                if(!mode.equals("Calibrate")&&(viewport==null||!viewport.contains((int)x,(int)y))){toast("Choose a point inside the calibrated game area");return true;}
                if(!mode.equals("Calibrate")&&steps.size()>=AttackStore.MAX_STEPS){toast("Maximum 500 steps");return true;}
                sx=ex=x;sy=ey=y;drawing=true;draft.clear();if(viewport!=null&&viewport.contains((int)x,(int)y))draft.add(viewport.normalized((int)x,(int)y));
            }else if(action==MotionEvent.ACTION_MOVE&&drawing){
                ex=x;ey=y;
                // Reserve the last slot for the release endpoint. Save and load
                // enforce the same path limit, so no saved attack disappears.
                if(mode.equals("Drag")&&viewport!=null&&viewport.contains((int)x,(int)y)
                        &&draft.size()<AttackStore.MAX_PATH_POINTS-1
                        &&pointCount()+draft.size()<AttackStore.MAX_TOTAL_POINTS-1)
                    draft.add(viewport.normalized((int)x,(int)y));
            }else if(action==MotionEvent.ACTION_UP&&drawing){
                drawing=false;ex=x;ey=y;
                try{
                    if(mode.equals("Calibrate")){
                        int l=Math.max(0,(int)Math.min(sx,ex)),t=Math.max(0,(int)Math.min(sy,ey));int r=Math.min(frame.getWidth(),(int)Math.max(sx,ex)),b=Math.min(frame.getHeight(),(int)Math.max(sy,ey));
                        if(r-l<100||b-t<100){toast("Draw a larger game area");return true;}
                        if(!steps.isEmpty()){toast("Clear existing steps before changing calibration");return true;}
                        viewport=new Viewport(l,t,r-l,b-t);
                    }else{
                        if(viewport==null||!viewport.contains((int)x,(int)y))throw new IllegalArgumentException("Gesture ended outside the game area");
                        PointN first=viewport.normalized((int)sx,(int)sy);
                        if(mode.equals("Drag")){draft.add(viewport.normalized((int)x,(int)y));addStep(new GestureStep(GestureStep.Kind.DRAG,draft,durationValue(),delayValue()));}
                        else addStep(new GestureStep(mode.equals("Hold")?GestureStep.Kind.HOLD:GestureStep.Kind.TAP,List.of(first),mode.equals("Tap")?80:durationValue(),delayValue()));
                    }
                    updateSummary();
                }catch(Exception err){toast(err.getMessage()==null?"Check duration and wait values":err.getMessage());}
            }else if(action==MotionEvent.ACTION_CANCEL){drawing=false;draft.clear();}
            invalidate();return true;
        }
        @Override protected void onDraw(Canvas c){
            geometry();c.drawBitmap(frame,null,imageRect,paint);
            paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(Ui.dp(getContext(),2));paint.setColor(0xff12b8b8);
            if(viewport!=null)c.drawRect(offsetX+viewport.left*scale,offsetY+viewport.top*scale,offsetX+(viewport.left+viewport.width)*scale,offsetY+(viewport.top+viewport.height)*scale,paint);
            if(drawing&&mode.equals("Calibrate"))c.drawRect(offsetX+Math.min(sx,ex)*scale,offsetY+Math.min(sy,ey)*scale,offsetX+Math.max(sx,ex)*scale,offsetY+Math.max(sy,ey)*scale,paint);
            if(viewport==null)return;
            for(int i=0;i<steps.size();i++){
                GestureStep g=steps.get(i);Path path=new Path();PointF a=screen(g.points.get(0));path.moveTo(a.x,a.y);
                for(PointN p:g.points){PointF q=screen(p);path.lineTo(q.x,q.y);}paint.setColor(0xff00d670);paint.setStyle(Paint.Style.STROKE);c.drawPath(path,paint);c.drawCircle(a.x,a.y,Ui.dp(getContext(),10),paint);
                paint.setStyle(Paint.Style.FILL);paint.setTextSize(Ui.dp(getContext(),12));c.drawText(""+(i+1),a.x+12,a.y-8,paint);
            }
            if(previewing){
                long elapsed=SystemClock.uptimeMillis()-previewAt;
                for(GestureStep g:steps){
                    if(elapsed<=g.durationMs){
                        double progress=Math.min(1.0,(double)elapsed/g.durationMs);
                        // Match the input executor's distance-based PathMeasure
                        // interpolation rather than advancing by sample index.
                        Path physical=new Path();PixelPoint first=viewport.map(g.points.get(0));physical.moveTo(first.x,first.y);
                        for(PointN point:g.points){PixelPoint p=viewport.map(point);physical.lineTo(p.x,p.y);}
                        PathMeasure measure=new PathMeasure(physical,false);float[] position={first.x,first.y};
                        if(measure.getLength()>0)measure.getPosTan((float)(progress*measure.getLength()),position,null);
                        paint.setStyle(Paint.Style.FILL);paint.setColor(0xff00e47c);
                        c.drawCircle(offsetX+position[0]*scale,offsetY+position[1]*scale,Ui.dp(getContext(),13),paint);break;
                    }
                    elapsed-=g.durationMs+g.delayAfterMs;if(elapsed<0)break;
                }
            }
        }
    }
}
