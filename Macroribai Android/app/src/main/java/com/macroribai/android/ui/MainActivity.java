package com.macroribai.android.ui;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.media.projection.*;
import android.os.*;
import android.provider.Settings;
import android.graphics.Bitmap;
import android.view.*;
import android.widget.*;
import com.macroribai.android.data.AttackStore;
import com.macroribai.android.service.*;
import com.macroribai.android.update.UpdateWatch;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public final class MainActivity extends Activity {
    private static final int CAPTURE=100,EXPORT=101,IMPORT=102;
    private LinearLayout content;
    private TextView liveStatus;
    private String page="Setup";
    private boolean captureRequestPending;
    private UpdateUi updateUi;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final Runnable poll=new Runnable(){public void run(){if(liveStatus!=null)liveStatus.setText(statusText());handler.postDelayed(this,700);}};
    @Override public void onCreate(Bundle state){super.onCreate(state);updateUi=new UpdateUi(this,this::stopSession);updateUi.restore(state);if(state!=null)page=state.getString("page","Setup");if(getIntent().getBooleanExtra("open_updates",false))page="Updates";render();}
    @Override protected void onSaveInstanceState(Bundle out){out.putString("page",page);updateUi.save(out);super.onSaveInstanceState(out);}
    @Override protected void onStart(){super.onStart();UpdateWatch.get(this).retain();}
    @Override protected void onStop(){UpdateWatch.get(this).release();super.onStop();}
    @Override protected void onResume(){super.onResume();handler.post(poll);render();updateUi.resume();}
    @Override protected void onPause(){handler.removeCallbacks(poll);updateUi.pause();super.onPause();}
    @Override protected void onDestroy(){updateUi.destroy();super.onDestroy();}
    @Override protected void onNewIntent(Intent intent){super.onNewIntent(intent);setIntent(intent);if(intent.getBooleanExtra("open_updates",false)){page="Updates";render();}}
    private String statusText(){return "Touch service: "+(MacroAccessibilityService.isConnected()?"Ready":"Enable in Accessibility")+"\nScreen capture: "+(SessionState.captureReady?"Ready · "+SessionState.captureWidth+" × "+SessionState.captureHeight+" · "+SessionState.frameCount+" frames":"Stopped")+"\n"+SessionState.message;}
    private void render(){
        updateUi.clearViews();
        LinearLayout root=Ui.column(this);Ui.title(root,"Macroribai Android");Ui.body(root,UpdateUi.version(this)+" · Android 14+ · Standalone");
        LinearLayout nav=new LinearLayout(this);
        for(String tab:new String[]{"Setup","Attacks","Diagnostics","Updates"}){Button b=new Button(this);b.setText(tab);b.setAllCaps(false);b.setTextSize(11);b.setPadding(0,0,0,0);b.setOnClickListener(v->{page=tab;render();});nav.addView(b,new LinearLayout.LayoutParams(0,-2,1));}root.addView(nav);
        ScrollView scroll=new ScrollView(this);content=Ui.column(this);scroll.addView(content);root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        LinearLayout status=Ui.card(content);liveStatus=Ui.text(this,statusText(),13,Ui.INK);status.addView(liveStatus);
        if(page.equals("Attacks"))attacksPage();else if(page.equals("Diagnostics"))diagnosticsPage();else if(page.equals("Updates"))updateUi.page(content);else setupPage();
        Ui.attach(this,root);
    }
    private void setupPage(){
        LinearLayout card=Ui.card(content);Ui.title(card,"Get ready");
        Ui.body(card,"This first build proves capture, calibration and gesture playback. Automatic loot search, farming, wall upgrades and event handling are on the roadmap; they are not enabled in this prototype.");
        Ui.button(card,"1. Enable gesture service",()->startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        Ui.body(card,"Choose Macroribai gestures in Accessibility. If Android shows Restricted settings, review the app information and use Android's normal settings flow. No root or USB debugging is needed.");
        Ui.button(card,"2. Allow notifications",()->{if(checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},200);else toast("Notifications already allowed");});
        Ui.button(card,"3. Start screen capture",this::requestCapture);
        Ui.body(card,"Use the Android capture prompt. Capture stays on only for this session. Locking or stopping screen sharing ends it.");
        Ui.button(card,"4. Run touch accuracy test",()->startActivity(new Intent(this,TouchTestActivity.class)));
        Ui.button(card,"Open Clash of Clans + floating tools",()->{
            if(!MacroAccessibilityService.isConnected()){toast("Enable the gesture service first");return;}
            if(!SessionState.captureReady){toast("Start screen capture first");return;}
            Intent launch=getPackageManager().getLaunchIntentForPackage(MacroAccessibilityService.GAME_PACKAGE);
            if(launch==null){toast("Clash of Clans is not installed in this Android profile");return;}
            FloatingControls.show();startActivity(launch);
        });
        Ui.button(card,"Stop session",this::stopSession);
        LinearLayout help=Ui.card(content);Ui.title(help,"Create your first attack");
        Ui.body(help,"Open the game, set the camera you want, then tap Capture for editor in the floating controls. Draw the exact game area, add taps/holds/drags, preview the green path, and Save. Reopen the game and select the saved attack. Play runs it once. The tools hide during replay; Pause/Stop stays in the capture notification.");
        Ui.body(help,"Keep the same screen orientation, game layout and camera position. If the screen changes, capture and calibrate again. This prototype has no automatic camera alignment or passive finger recorder.");
    }
    private void requestCapture(){
        if(captureRequestPending){toast("Finish the current capture request first");return;}
        if(SessionState.captureReady){toast("Capture is already active");return;}
        MediaProjectionManager manager=getSystemService(MediaProjectionManager.class);
        captureRequestPending=true;
        startActivityForResult(manager.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay()),CAPTURE);
    }
    private void stopSession(){if(MacroAccessibilityService.instance()!=null)MacroAccessibilityService.instance().stopPlayback();stopService(new Intent(this,CaptureService.class));FloatingControls.hide();}
    private void attacksPage(){
        LinearLayout card=Ui.card(content);Ui.title(card,"Saved attacks");Ui.body(card,"Each attack keeps its calibrated game area, normalized path and timing. Capture a fresh game image from the floating tools to create a new one.");
        List<AttackStore.Attack> list=AttackStore.load(this);if(list.isEmpty())Ui.body(card,"No attacks yet.");
        for(AttackStore.Attack attack:list){
            LinearLayout row=Ui.card(content);Ui.title(row,attack.name);Ui.body(row,attack.steps.size()+" steps · reference display "+attack.displayWidth+" × "+attack.displayHeight);
            Ui.button(row,"Preview / edit",()->startActivity(new Intent(this,EditorActivity.class).putExtra("attack_name",attack.name)));
            Ui.button(row,"Delete",()->new AlertDialog.Builder(this).setMessage("Delete '"+attack.name+"'?").setNegativeButton("Cancel",null).setPositiveButton("Delete",(d,w)->{AttackStore.delete(this,attack.name);render();}).show());
        }
        LinearLayout exchange=Ui.card(content);Ui.button(exchange,"Export attacks JSON",()->startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/json").putExtra(Intent.EXTRA_TITLE,"Macroribai-attacks.json").addCategory(Intent.CATEGORY_OPENABLE),EXPORT));
        Ui.button(exchange,"Import attacks JSON",()->startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("application/json").addCategory(Intent.CATEGORY_OPENABLE),IMPORT));
        Ui.body(exchange,"Export contains coordinates and timing. Screenshot previews stay on this phone.");
    }
    private void diagnosticsPage(){
        LinearLayout card=Ui.card(content);Ui.title(card,"Diagnostics");
        Ui.button(card,"Show floating tools",()->{if(!MacroAccessibilityService.isConnected())toast("Enable Accessibility first");else FloatingControls.show();});
        Ui.button(card,"Touch accuracy test",()->startActivity(new Intent(this,TouchTestActivity.class)));
        Ui.button(card,"Preview latest captured frame",()->{Bitmap b=CaptureService.snapshot();if(b==null){toast("Start capture first");return;}ImageView image=new ImageView(this);image.setAdjustViewBounds(true);image.setImageBitmap(b);new AlertDialog.Builder(this).setTitle("Capture preview").setView(image).setPositiveButton("Close",null).setOnDismissListener(d->{image.setImageDrawable(null);b.recycle();}).show();});
        Ui.button(card,"Share diagnostic text",()->{
            String text="Macroribai Android "+UpdateUi.version(this)+"\nAndroid "+Build.VERSION.RELEASE+" / "+Build.MANUFACTURER+" "+Build.MODEL+"\n"+statusText()+"\n\n"+String.join("\n",SessionState.logLines());
            startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT,text),"Share diagnostics"));
        });
        Ui.button(card,"Refresh log",this::render);Ui.body(card,String.join("\n",SessionState.logLines()));
        LinearLayout roadmap=Ui.card(content);Ui.title(roadmap,"Next milestones");Ui.body(roadmap,"Loot digits/OCR and template detection → search/attack/battle loop → Gold/Elixir wall upgrades → rewards and chest events → battery/thermal controls and multi-brand testing.");
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==CAPTURE){
            if(result!=RESULT_OK||data==null){captureRequestPending=false;SessionState.log("Screen capture was not approved");render();return;}
            try{startForegroundService(new Intent(this,CaptureService.class).setAction(CaptureService.ACTION_START).putExtra(CaptureService.EXTRA_RESULT_CODE,result).putExtra(CaptureService.EXTRA_RESULT_DATA,data));}
            catch(RuntimeException error){SessionState.log("Capture could not start — keep Macroribai visible and approve capture again");toast(SessionState.message);render();}
            handler.postDelayed(()->captureRequestPending=false,2000);return;
        }
        if(result!=RESULT_OK||data==null||data.getData()==null)return;
        try{
            if(request==EXPORT){JSONArray array=new JSONArray();for(AttackStore.Attack a:AttackStore.load(this))array.put(AttackStore.encode(a));try(OutputStream out=getContentResolver().openOutputStream(data.getData(),"wt")){if(out==null)throw new IOException("Cannot open file");out.write(new JSONObject().put("format",1).put("attacks",array).toString(2).getBytes(StandardCharsets.UTF_8));}toast("Attacks exported");}
            if(request==IMPORT){
                byte[] raw;try(InputStream in=getContentResolver().openInputStream(data.getData())){if(in==null)throw new IOException("Cannot read file");raw=in.readNBytes(1_048_577);}
                if(raw.length>1_048_576)throw new IOException("Import is larger than 1 MB");JSONObject obj=new JSONObject(new String(raw,StandardCharsets.UTF_8));if(obj.getInt("format")!=1)throw new IOException("Unsupported file version");JSONArray arr=obj.getJSONArray("attacks");if(arr.length()>100)throw new IOException("Maximum 100 attacks per import");List<AttackStore.Attack> imported=new ArrayList<>();for(int i=0;i<arr.length();i++)imported.add(AttackStore.decode(arr.getJSONObject(i)));
                new AlertDialog.Builder(this).setMessage("Import "+imported.size()+" attack(s)? Matching names will be replaced. Screen calibration must match before replay.").setNegativeButton("Cancel",null).setPositiveButton("Import",(d,w)->{try{for(AttackStore.Attack a:imported)AttackStore.save(this,a);render();toast("Imported");}catch(Exception e){toast("Import failed: "+e.getMessage());}}).show();
            }
        }catch(Exception e){toast("Could not complete action: "+e.getMessage());}
    }
    private void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
}
